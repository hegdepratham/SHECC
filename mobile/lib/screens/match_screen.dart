import 'dart:async';
import 'dart:convert';
import 'package:chess/chess.dart' as ch;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../services/api_client.dart';
import '../services/local_stockfish.dart';
import '../services/shecc_prefs.dart';
import '../theme.dart';
import '../widgets/chess_avatar.dart';
import '../widgets/chess_board.dart';
import '../widgets/error_dialog.dart';
import 'game_report_screen.dart';

enum MatchMode { online1v1, spectate, bot, offline1v1, analysis, boardEditor, reviewReplay, puzzle }

class MatchScreen extends StatefulWidget {
  final SheccApiClient api;
  final MatchMode mode;
  final String title;
  final Map<String, dynamic> currentUser;
  final String? matchId;
  final String? botId;
  final String humanColor; // "white" | "black"
  final String? reviewGameId;
  final List<String>? initialMovesUci;
  final String? initialFen;
  final List<dynamic>? puzzles;
  final int initialPuzzleIdx;
  final bool oneHandMode;

  const MatchScreen({
    super.key,
    required this.api,
    required this.mode,
    required this.title,
    required this.currentUser,
    this.matchId,
    this.botId,
    this.humanColor = 'white',
    this.reviewGameId,
    this.initialMovesUci,
    this.initialFen,
    this.puzzles,
    this.initialPuzzleIdx = 0,
    this.oneHandMode = false,
  });

  @override
  State<MatchScreen> createState() => _MatchScreenState();
}

class _MatchScreenState extends State<MatchScreen> {
  late ch.Chess _game;
  bool _flipped = false;
  bool _autoFlipOffline = false;
  BoardPalette get _palette => SheccPrefs.currentPalette;

  final List<String> _movesUci = [];
  final List<String> _movesSan = [];
  int _viewPly = 0;

  // Online 1v1 / Spectator state
  WebSocketChannel? _channel;
  StreamSubscription? _wsSub;
  Timer? _clockTimer;
  String _onlineStatus = 'ongoing';
  String _result = '*';
  String _termination = 'ongoing';
  String _turnStr = 'white';
  int _whiteMs = 180000;
  int _blackMs = 180000;
  int _spectators = 0;
  String? _drawOfferBy;
  Map<String, dynamic>? _whiteMeta;
  Map<String, dynamic>? _blackMeta;

  // Bot, Analysis, Puzzle & Review state
  bool _botThinking = false;
  bool _gameSaved = false;
  String? _savedBotGameId;
  Map<String, dynamic>? _reviewData;
  bool _reviewLoading = false;
  String? _botRationale;
  String? _lastBotMoveUci;
  String? _feedbackVote;
  double? _liveEvalCp;
  String? _liveBestUci;
  String? _liveBestSan;
  bool _analyzingPos = false;

  // Premove & ergonomics state
  String? _premoveFrom;
  String? _premoveTo;
  late bool _oneHandMode;

  // Puzzle trainer state
  int _puzzleIdx = 0;
  bool _puzzleSolved = false;
  bool _puzzleHint = false;
  String? _puzzleStatusText;

  // Editor state
  String _editorBrush = 'P';

  Map<String, dynamic>? get _curPuzzle {
    final list = widget.puzzles;
    if (list == null || list.isEmpty || _puzzleIdx < 0 || _puzzleIdx >= list.length) {
      return null;
    }
    return Map<String, dynamic>.from(list[_puzzleIdx] as Map);
  }

  @override
  void initState() {
    super.initState();
    _oneHandMode = widget.oneHandMode;
    _game = widget.initialFen != null ? ch.Chess.fromFEN(widget.initialFen!) : ch.Chess();
    _flipped = widget.humanColor == 'black';

    if (widget.mode == MatchMode.online1v1 || widget.mode == MatchMode.spectate) {
      _connectMatchWs();
    } else if (widget.mode == MatchMode.reviewReplay && widget.reviewGameId != null) {
      _loadReplayAndReview();
    } else if (widget.mode == MatchMode.puzzle && (widget.puzzles?.isNotEmpty ?? false)) {
      _loadPuzzleAt(widget.initialPuzzleIdx);
    } else if (widget.mode == MatchMode.analysis) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _refreshLiveAnalysis());
    } else if (widget.mode == MatchMode.bot && widget.humanColor == 'black') {
      WidgetsBinding.instance.addPostFrameCallback((_) => _triggerBotMove());
    }
  }

  void _loadPuzzleAt(int index) {
    final list = widget.puzzles;
    if (list == null || list.isEmpty) return;
    final idx = index % list.length;
    final p = Map<String, dynamic>.from(list[idx] as Map);
    final fen = p['fen']?.toString() ?? ch.Chess.DEFAULT_POSITION;
    setState(() {
      _puzzleIdx = idx;
      _puzzleSolved = false;
      _puzzleHint = false;
      _puzzleStatusText = null;
      _movesUci.clear();
      _movesSan.clear();
      _viewPly = 0;
      _game = ch.Chess.fromFEN(fen);
      _flipped = (p['turn']?.toString() ?? 'white') == 'black';
    });
  }

  Future<void> _refreshLiveAnalysis() async {
    if (widget.mode != MatchMode.analysis || _analyzingPos) return;
    setState(() => _analyzingPos = true);
    try {
      final localRes = await LocalStockfishService.analysePosition(
        fen: _game.fen,
        depth: 12,
        movetime: 450,
      );
      final res = localRes ?? await widget.api.analyzePosition(fen: _game.fen, depth: 10);
      if (!mounted) return;
      setState(() {
        _liveEvalCp = (res['eval_cp'] as num?)?.toDouble();
        _liveBestUci = res['best_uci']?.toString();
        _liveBestSan = res['best_san']?.toString();
      });
    } catch (_) {
      // Graceful fallback when talking to an un-redeployed server or offline
    } finally {
      if (mounted) setState(() => _analyzingPos = false);
    }
  }

  @override
  void dispose() {
    _clockTimer?.cancel();
    _wsSub?.cancel();
    _channel?.sink.close();
    if (widget.mode == MatchMode.analysis || widget.mode == MatchMode.reviewReplay || _reviewData != null) {
      LocalStockfishService.stop();
    }
    super.dispose();
  }

  void _connectMatchWs() {
    if (widget.matchId == null) return;
    _channel = widget.api.connectMatch(widget.matchId!);
    _wsSub = _channel!.stream.listen((raw) {
      final data = jsonDecode(raw.toString());
      if (data is! Map<String, dynamic>) return;
      if (data['type'] == 'error') {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(data['detail']?.toString() ?? 'Error')),
          );
        }
        return;
      }
      if (data['type'] == 'joined' || data['type'] == 'state') {
        _applyServerSnapshot(data);
      }
    });

    _clockTimer = Timer.periodic(const Duration(milliseconds: 250), (_) {
      if (!mounted || _onlineStatus != 'ongoing') return;
      setState(() {
        if (_turnStr == 'white') {
          _whiteMs = (_whiteMs - 250).clamp(0, 3600000);
        } else {
          _blackMs = (_blackMs - 250).clamp(0, 3600000);
        }
      });
    });
  }

  void _applyServerSnapshot(Map<String, dynamic> snap) {
    final fen = snap['fen']?.toString();
    final moves = (snap['moves_uci'] as List<dynamic>?)?.map((e) => e.toString()).toList() ?? [];
    final white = snap['white'] as Map<String, dynamic>?;
    final black = snap['black'] as Map<String, dynamic>?;

    if (!mounted) return;
    setState(() {
      if (fen != null && fen.isNotEmpty) {
        _game = ch.Chess.fromFEN(fen);
      }
      _movesUci
        ..clear()
        ..addAll(moves);
      _viewPly = _movesUci.length;
      _onlineStatus = snap['status']?.toString() ?? 'ongoing';
      _result = snap['result']?.toString() ?? '*';
      _termination = snap['termination']?.toString() ?? 'ongoing';
      _turnStr = snap['turn']?.toString() ?? 'white';
      _drawOfferBy = snap['draw_offer_by']?.toString();
      _spectators = (snap['spectator_count'] as num?)?.toInt() ?? 0;
      _whiteMeta = white;
      _blackMeta = black;
      if (white != null) _whiteMs = (white['clock_ms'] as num?)?.toInt() ?? _whiteMs;
      if (black != null) _blackMs = (black['clock_ms'] as num?)?.toInt() ?? _blackMs;

      if (widget.mode == MatchMode.online1v1 && white != null) {
        _flipped = white['id'] != widget.currentUser['id'];
      }
    });
    if (widget.mode == MatchMode.online1v1 && _onlineStatus == 'ongoing') {
      WidgetsBinding.instance.addPostFrameCallback((_) => _tryExecutePremove());
    }
  }

  void _onPremove(String from, String to) {
    setState(() {
      _premoveFrom = from;
      _premoveTo = to;
    });
  }

  void _clearPremove() {
    if (_premoveFrom == null && _premoveTo == null) return;
    setState(() {
      _premoveFrom = null;
      _premoveTo = null;
    });
  }

  void _tryExecutePremove() {
    if (!mounted || _premoveFrom == null || _premoveTo == null || _game.game_over || _onlineStatus != 'ongoing') {
      return;
    }
    ch.Color? myCol;
    if (widget.mode == MatchMode.online1v1 && _whiteMeta != null) {
      myCol = _whiteMeta!['id'] == widget.currentUser['id'] ? ch.Color.WHITE : ch.Color.BLACK;
    } else if (widget.mode == MatchMode.bot) {
      myCol = widget.humanColor == 'white' ? ch.Color.WHITE : ch.Color.BLACK;
    }
    if (myCol == null || _game.turn != myCol) return;

    final from = _premoveFrom!;
    final to = _premoveTo!;
    final piece = _game.get(from);
    final isPromo = piece != null &&
        piece.type == ch.PieceType.PAWN &&
        ((piece.color == ch.Color.WHITE && to.endsWith('8')) ||
            (piece.color == ch.Color.BLACK && to.endsWith('1')));
    final legal = _game.generate_moves({'square': from}).any((m) => m.toAlgebraic == to);
    setState(() {
      _premoveFrom = null;
      _premoveTo = null;
    });
    if (legal) {
      _onHumanMove(from, to, isPromo ? 'q' : null);
    }
  }

  Future<void> _loadReplayAndReview() async {
    setState(() => _reviewLoading = true);
    try {
      final st = await widget.api.getMatchState(widget.reviewGameId!);
      final ucis = (st['moves_uci'] as List<dynamic>?)?.map((e) => e.toString()).toList() ?? [];
      final localRev = await LocalStockfishService.reviewGame(movesUci: ucis, depth: 10, movetimePerMove: 180);
      final rev = localRev ?? await widget.api.reviewGame(widget.reviewGameId!);
      if (!mounted) return;
      _rebuildFromUcis(ucis, ucis.length);
      setState(() {
        _reviewData = rev;
        _result = st['result']?.toString() ?? '*';
        _termination = st['termination']?.toString() ?? 'completed';
      });
    } catch (e) {
      if (mounted) {
        showCopyableError(context, 'Review Load Failed', e);
      }
    } finally {
      if (mounted) setState(() => _reviewLoading = false);
    }
  }

  void _rebuildFromUcis(List<String> ucis, int targetPly) {
    final g = widget.initialFen != null ? ch.Chess.fromFEN(widget.initialFen!) : ch.Chess();
    final sans = <String>[];
    for (var i = 0; i < ucis.length; i++) {
      final u = ucis[i];
      if (u.length < 4) break;
      final before = g.history.length;
      g.move({
        'from': u.substring(0, 2),
        'to': u.substring(2, 4),
        if (u.length > 4) 'promotion': u.substring(4, 5),
      });
      if (g.history.length > before) {
        final hist = g.getHistory();
        if (hist.isNotEmpty) sans.add(hist.last.toString());
      }
    }

    final displayG = widget.initialFen != null ? ch.Chess.fromFEN(widget.initialFen!) : ch.Chess();
    for (var i = 0; i < targetPly && i < ucis.length; i++) {
      final u = ucis[i];
      displayG.move({
        'from': u.substring(0, 2),
        'to': u.substring(2, 4),
        if (u.length > 4) 'promotion': u.substring(4, 5),
      });
    }
    setState(() {
      _movesUci
        ..clear()
        ..addAll(ucis);
      _movesSan
        ..clear()
        ..addAll(sans);
      _viewPly = targetPly.clamp(0, ucis.length);
      _game = displayG;
    });
  }

  void _onHumanMove(String from, String to, String? promo) {
    final uci = '$from$to${promo ?? ''}';
    if (widget.mode == MatchMode.online1v1) {
      _channel?.sink.add(jsonEncode({'type': 'move', 'uci': uci}));
      return;
    }

    if (_viewPly < _movesUci.length) {
      _movesUci.removeRange(_viewPly, _movesUci.length);
      _movesSan.removeRange(_viewPly, _movesSan.length);
    }

    final ok = _game.move({'from': from, 'to': to, 'promotion': ?promo});
    if (!ok) return;
    if (SheccPrefs.hapticsEnabled.value) {
      if (_game.in_check || _game.in_checkmate) {
        HapticFeedback.heavyImpact();
      } else {
        HapticFeedback.lightImpact();
      }
    }
    final san = _game.getHistory().isNotEmpty ? _game.getHistory().last.toString() : uci;

    if (widget.mode == MatchMode.puzzle) {
      final pz = _curPuzzle;
      final expectedUci = (pz?['best_uci']?.toString() ?? '').toLowerCase();
      final isCorrect = uci.toLowerCase() == expectedUci || _game.in_checkmate;
      if (isCorrect) {
        setState(() {
          _puzzleSolved = true;
          _puzzleStatusText = 'Correct! Best move ${pz?['best_san'] ?? expectedUci}';
          _movesUci.add(uci);
          _movesSan.add(san);
          _viewPly = _movesUci.length;
        });
      } else {
        _game.undo();
        setState(() {
          _puzzleSolved = false;
          _puzzleStatusText = 'Not quite ($san). Try another move or tap Hint.';
        });
      }
      return;
    }

    setState(() {
      _movesUci.add(uci);
      _movesSan.add(san);
      _viewPly = _movesUci.length;
      if (widget.mode == MatchMode.offline1v1 && _autoFlipOffline && !_game.game_over) {
        _flipped = _game.turn == ch.Color.BLACK;
      }
    });

    _checkLocalTermination();
    if (widget.mode == MatchMode.analysis) {
      _refreshLiveAnalysis();
    }
    if (widget.mode == MatchMode.bot && !_game.game_over) {
      _triggerBotMove();
    }
  }

  Future<void> _triggerBotMove() async {
    if (_botThinking || _game.game_over || widget.botId == null) return;
    setState(() => _botThinking = true);
    try {
      final res = await widget.api.playBotMove(
        fen: _game.fen,
        botId: widget.botId!,
        ply: _movesUci.length,
      );
      final uci = res['uci']?.toString() ?? '';
      if (uci.length >= 4 && mounted) {
        final ok = _game.move({
          'from': uci.substring(0, 2),
          'to': uci.substring(2, 4),
          if (uci.length > 4) 'promotion': uci.substring(4, 5),
        });
        if (ok) {
          final san = _game.getHistory().isNotEmpty ? _game.getHistory().last.toString() : uci;
          setState(() {
            _movesUci.add(uci);
            _movesSan.add(san);
            _viewPly = _movesUci.length;
            _lastBotMoveUci = uci;
            _feedbackVote = null;
            final rat = res['rationale']?.toString();
            if (rat != null && rat.isNotEmpty) _botRationale = rat;
            final cp = (res['eval_cp'] as num?)?.toDouble();
            if (cp != null) _liveEvalCp = cp;
          });
          _checkLocalTermination();
          if (!_game.game_over) {
            WidgetsBinding.instance.addPostFrameCallback((_) => _tryExecutePremove());
          }
        }
      }
    } catch (e) {
      if (mounted) {
        showCopyableError(context, 'Bot Move Error', e);
      }
    } finally {
      if (mounted) setState(() => _botThinking = false);
    }
  }

  Future<void> _checkLocalTermination() async {
    if (!_game.game_over) return;
    String res = '1/2-1/2';
    String term = 'draw';
    if (_game.in_checkmate) {
      res = _game.turn == ch.Color.WHITE ? '0-1' : '1-0';
      term = 'checkmate';
    } else if (_game.in_stalemate) {
      term = 'stalemate';
    } else if (_game.insufficient_material) {
      term = 'insufficient';
    } else if (_game.in_threefold_repetition) {
      term = 'repetition';
    } else if (_game.in_draw) {
      term = '50move';
    }
    setState(() {
      _onlineStatus = 'finished';
      _result = res;
      _termination = term;
    });

    if (widget.mode == MatchMode.bot && !_gameSaved && widget.botId != null) {
      _gameSaved = true;
      try {
        final fin = await widget.api.finishBotGame(
          botId: widget.botId!,
          humanColor: widget.humanColor,
          movesUci: List<String>.from(_movesUci),
          result: res,
          termination: term,
        );
        if (mounted) {
          setState(() => _savedBotGameId = fin['game_id']?.toString());
        }
      } catch (_) {}
    }
  }

  void _onEditorSquareTap(String sq) {
    setState(() {
      if (_editorBrush == 'ERASE') {
        _game.remove(sq);
      } else {
        final isWhite = _editorBrush == _editorBrush.toUpperCase();
        final pType = ch.Chess.PIECE_TYPES[_editorBrush.toLowerCase()];
        if (pType != null) {
          _game.put(ch.Piece(pType, isWhite ? ch.Color.WHITE : ch.Color.BLACK), sq);
        }
      }
    });
  }

  String _formatClock(int ms) {
    final totalSec = (ms / 1000).ceil().clamp(0, 35999);
    final m = totalSec ~/ 60;
    final s = totalSec % 60;
    return '${m.toString().padLeft(2, '0')}:${s.toString().padLeft(2, '0')}';
  }

  @override
  Widget build(BuildContext context) {
    final lastUci = (_viewPly > 0 && _viewPly <= _movesUci.length)
        ? _movesUci[_viewPly - 1]
        : (widget.mode == MatchMode.online1v1 || widget.mode == MatchMode.spectate)
            ? (_movesUci.isNotEmpty ? _movesUci.last : null)
            : null;
    final fromSq = (lastUci != null && lastUci.length >= 4) ? lastUci.substring(0, 2) : null;
    final toSq = (lastUci != null && lastUci.length >= 4) ? lastUci.substring(2, 4) : null;

    ch.Color? allowedCol;
    if (widget.mode == MatchMode.online1v1 && _whiteMeta != null) {
      allowedCol = _whiteMeta!['id'] == widget.currentUser['id'] ? ch.Color.WHITE : ch.Color.BLACK;
    } else if (widget.mode == MatchMode.bot) {
      allowedCol = widget.humanColor == 'white' ? ch.Color.WHITE : ch.Color.BLACK;
    } else if (widget.mode == MatchMode.puzzle) {
      allowedCol = (_curPuzzle?['turn']?.toString() ?? 'white') == 'black' ? ch.Color.BLACK : ch.Color.WHITE;
    }

    final reviewPlies = (_reviewData?['plies'] as List<dynamic>?) ?? [];
    final curReviewPly = (_reviewData != null && _viewPly > 0 && _viewPly <= reviewPlies.length)
        ? reviewPlies[_viewPly - 1]
        : null;
    final curReviewLabel = curReviewPly?['label']?.toString();
    final curBadgeSq = (curReviewPly != null && toSq != null) ? toSq : null;
    final curBadgeGlyph = curReviewLabel != null ? reviewBadgeGlyph(curReviewLabel) : null;
    final curBadgeColor = curReviewLabel != null ? reviewLabelColor(curReviewLabel) : null;

    String? arrowFrom;
    String? arrowTo;
    if (widget.mode == MatchMode.analysis && _liveBestUci != null && _liveBestUci!.length >= 4) {
      arrowFrom = _liveBestUci!.substring(0, 2);
      arrowTo = _liveBestUci!.substring(2, 4);
    } else if (widget.mode == MatchMode.puzzle && _puzzleHint) {
      final b = _curPuzzle?['best_uci']?.toString() ?? '';
      if (b.length >= 4) {
        arrowFrom = b.substring(0, 2);
        arrowTo = b.substring(2, 4);
      }
    } else if (curReviewPly != null &&
        curReviewLabel != 'Best' &&
        curReviewLabel != 'Brilliant' &&
        curReviewLabel != 'Great') {
      final best = curReviewPly['best_uci']?.toString() ?? '';
      if (best.length >= 4) {
        arrowFrom = best.substring(0, 2);
        arrowTo = best.substring(2, 4);
      }
    }

    final interactive = widget.mode != MatchMode.spectate &&
        widget.mode != MatchMode.reviewReplay &&
        !(_puzzleSolved && widget.mode == MatchMode.puzzle) &&
        _onlineStatus == 'ongoing' &&
        (_viewPly == _movesUci.length || widget.mode == MatchMode.boardEditor);

    final canPremove = (widget.mode == MatchMode.online1v1 || widget.mode == MatchMode.bot) &&
        _onlineStatus == 'ongoing' &&
        _viewPly == _movesUci.length;

    final boardWidget = SheccChessBoard(
      game: _game,
      flipped: _flipped,
      interactive: interactive,
      allowedColor: allowedCol,
      lastMoveFrom: fromSq,
      lastMoveTo: toSq,
      premoveFrom: _premoveFrom,
      premoveTo: _premoveTo,
      arrowFrom: arrowFrom,
      arrowTo: arrowTo,
      arrowColor: curReviewPly != null
          ? SheccColors.onlineGreen
          : (widget.mode == MatchMode.puzzle ? SheccColors.accentAmber : SheccColors.accentCyan),
      badgeSquare: curBadgeSq,
      badgeGlyph: curBadgeGlyph,
      badgeColor: curBadgeColor,
      palette: _palette,
      onMove: widget.mode == MatchMode.boardEditor ? null : _onHumanMove,
      onPremove: canPremove ? _onPremove : null,
      onSquareTap: widget.mode == MatchMode.boardEditor ? _onEditorSquareTap : null,
    );

    final showEvalBar = widget.mode == MatchMode.analysis || (widget.mode == MatchMode.bot && _liveEvalCp != null);
    final controlsWithoutEval = <Widget>[
      if (_premoveFrom != null && _premoveTo != null)
        Container(
          margin: const EdgeInsets.only(bottom: 8),
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
          decoration: BoxDecoration(
            color: SheccColors.accentBlue.withValues(alpha: 0.18),
            borderRadius: BorderRadius.circular(10),
            border: Border.all(color: SheccColors.accentBlue),
          ),
          child: Row(
            children: [
              const Icon(Icons.bolt_rounded, size: 16, color: SheccColors.accentCyan),
              const SizedBox(width: 6),
              Expanded(
                child: Text(
                  'Premove queued: $_premoveFrom → $_premoveTo',
                  style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700),
                ),
              ),
              TextButton(
                onPressed: _clearPremove,
                style: TextButton.styleFrom(visualDensity: VisualDensity.compact),
                child: const Text('Cancel'),
              ),
            ],
          ),
        ),
      if (widget.mode == MatchMode.puzzle) _buildPuzzlePanel(),
      if (widget.mode == MatchMode.bot && _botRationale != null) _buildBotRationaleAndFeedbackCard(),
      if (widget.mode == MatchMode.boardEditor) _buildEditorPalette(),
      if (_onlineStatus == 'finished') _buildResultBanner(),
      if (_drawOfferBy != null && widget.mode == MatchMode.online1v1 && _onlineStatus == 'ongoing')
        _buildDrawOfferBanner(),
      if (widget.mode == MatchMode.online1v1 && _onlineStatus == 'ongoing') _buildOnlineControls(),
      if (widget.mode == MatchMode.offline1v1)
        SwitchListTile(
          value: _autoFlipOffline,
          onChanged: (v) => setState(() => _autoFlipOffline = v),
          title: const Text('Auto-Flip Each Turn', style: TextStyle(fontSize: 13)),
          dense: true,
        ),
      if (_reviewLoading) const LinearProgressIndicator(),
      if (_reviewData != null) _buildGameReviewCard(),
    ];

    final sideControls = <Widget>[
      if (showEvalBar) _buildEvalBarWidget(),
      if (widget.mode != MatchMode.boardEditor && widget.mode != MatchMode.puzzle) _buildMoveNavigator(),
      ...controlsWithoutEval,
    ];

    return Scaffold(
      appBar: AppBar(
        title: Text(widget.title, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w800)),
        actions: [
          if (widget.mode == MatchMode.spectate || widget.mode == MatchMode.online1v1)
            Padding(
              padding: const EdgeInsets.only(right: 6),
              child: Chip(
                avatar: const Icon(Icons.visibility, size: 15, color: SheccColors.accentCyan),
                label: Text('$_spectators'),
                visualDensity: VisualDensity.compact,
                backgroundColor: SheccColors.bgCard,
              ),
            ),
          IconButton(
            onPressed: () => setState(() => _oneHandMode = !_oneHandMode),
            icon: Icon(
              _oneHandMode ? Icons.pan_tool_alt : Icons.pan_tool_alt_outlined,
              color: _oneHandMode ? SheccColors.accentCyan : null,
            ),
            tooltip: 'One-Hand Mode',
          ),
          IconButton(
            onPressed: () => setState(() => _flipped = !_flipped),
            icon: const Icon(Icons.swap_vert_rounded),
            tooltip: 'Flip Board',
          ),
        ],
      ),
      body: LayoutBuilder(
        builder: (ctx, constraints) {
          final isWide = constraints.maxWidth >= 640;
          if (isWide) {
            // Split-screen / tablet / landscape side-by-side layout
            final maxBoardSide = (constraints.maxHeight - 110).clamp(220.0, constraints.maxWidth * 0.56);
            return Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                  child: SizedBox(
                    width: maxBoardSide,
                    child: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        _buildPlayerStrip(isTop: true),
                        const SizedBox(height: 6),
                        Expanded(child: Center(child: boardWidget)),
                        const SizedBox(height: 6),
                        _buildPlayerStrip(isTop: false),
                      ],
                    ),
                  ),
                ),
                const VerticalDivider(width: 1, color: SheccColors.border),
                Expanded(
                  child: SingleChildScrollView(
                    padding: const EdgeInsets.all(12),
                    child: Column(children: sideControls),
                  ),
                ),
              ],
            );
          }

          // Portrait / narrow split-screen stacked layout (supports One-Hand bottom-anchored mode)
          return Column(
            children: [
              if (!_oneHandMode) _buildPlayerStrip(isTop: true),
              Expanded(
                child: SingleChildScrollView(
                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                  child: Column(
                    children: [
                      if (_oneHandMode) ...[
                        const SizedBox(height: 28),
                        _buildPlayerStrip(isTop: true),
                        const SizedBox(height: 6),
                      ],
                      if (showEvalBar) _buildEvalBarWidget(),
                      boardWidget,
                      if (widget.mode != MatchMode.boardEditor && widget.mode != MatchMode.puzzle) ...[
                        const SizedBox(height: 6),
                        _buildMoveNavigator(),
                      ],
                      const SizedBox(height: 6),
                      _buildPlayerStrip(isTop: false),
                      const SizedBox(height: 8),
                      ...controlsWithoutEval,
                    ],
                  ),
                ),
              ),
            ],
          );
        },
      ),
    );
  }

  ({String capturedText, int advantage}) _materialInfoFor(bool forWhite) {
    final placement = _game.fen.split(' ').first;
    final counts = <String, int>{
      'P': 0, 'N': 0, 'B': 0, 'R': 0, 'Q': 0,
      'p': 0, 'n': 0, 'b': 0, 'r': 0, 'q': 0,
    };
    for (final chCode in placement.split('')) {
      if (counts.containsKey(chCode)) {
        counts[chCode] = counts[chCode]! + 1;
      }
    }
    final wMat = counts['P']! + counts['N']! * 3 + counts['B']! * 3 + counts['R']! * 5 + counts['Q']! * 9;
    final bMat = counts['p']! + counts['n']! * 3 + counts['b']! * 3 + counts['r']! * 5 + counts['q']! * 9;
    final adv = forWhite ? (wMat - bMat) : (bMat - wMat);
    const startCounts = {'P': 8, 'N': 2, 'B': 2, 'R': 2, 'Q': 1};
    const glyphs = {'Q': '♛', 'R': '♜', 'B': '♝', 'N': '♞', 'P': '♟'};
    final buf = StringBuffer();
    for (final k in const ['Q', 'R', 'B', 'N', 'P']) {
      final oppKey = forWhite ? k.toLowerCase() : k;
      final missing = (startCounts[k]! - (counts[oppKey] ?? 0)).clamp(0, 8);
      for (var i = 0; i < missing; i++) {
        buf.write(glyphs[k]);
      }
    }
    return (capturedText: buf.toString(), advantage: adv > 0 ? adv : 0);
  }

  Widget _buildPlayerStrip({required bool isTop}) {
    final showWhite = _flipped ? isTop : !isTop;
    String name;
    int? elo;
    int? ms;
    String? av;

    if (widget.mode == MatchMode.online1v1 || widget.mode == MatchMode.spectate) {
      final meta = showWhite ? _whiteMeta : _blackMeta;
      name = meta?['username']?.toString() ?? (showWhite ? 'White' : 'Black');
      elo = (meta?['elo'] as num?)?.toInt();
      ms = showWhite ? _whiteMs : _blackMs;
      av = widget.api.resolveUrl(meta?['avatar_url']?.toString());
    } else if (widget.mode == MatchMode.bot) {
      final isHuman = (showWhite && widget.humanColor == 'white') || (!showWhite && widget.humanColor == 'black');
      name = isHuman ? widget.currentUser['username'].toString() : (widget.botId ?? 'Bot');
      elo = isHuman ? (widget.currentUser['elo_blitz'] as num?)?.toInt() : null;
      av = isHuman ? widget.api.resolveUrl(widget.currentUser['avatar_url']?.toString()) : null;
    } else {
      name = showWhite ? 'White' : 'Black';
    }

    final isActive = (showWhite && _game.turn == ch.Color.WHITE) || (!showWhite && _game.turn == ch.Color.BLACK);
    final isLowTime = ms != null && ms < 20000 && _onlineStatus == 'ongoing';
    final mat = _materialInfoFor(showWhite);

    return Container(
      margin: const EdgeInsets.symmetric(horizontal: 12, vertical: 2),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: SheccColors.bgPanel,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(
          color: isActive && _onlineStatus == 'ongoing' ? SheccColors.accentBlue : SheccColors.border,
        ),
      ),
      child: Row(
        children: [
          SheccAvatar(username: name, avatarUrl: av, radius: 16),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  elo != null ? '$name ($elo)' : name,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5),
                ),
                if (mat.capturedText.isNotEmpty || mat.advantage > 0)
                  Text(
                    mat.advantage > 0 ? '${mat.capturedText} +${mat.advantage}' : mat.capturedText,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontSize: 11, color: SheccColors.textMuted),
                  ),
              ],
            ),
          ),
          if (_botThinking && !isActive && widget.mode == MatchMode.bot)
            const Text('Thinking...', style: TextStyle(color: SheccColors.accentCyan, fontSize: 11)),
          if (ms != null)
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
              decoration: BoxDecoration(
                color: isLowTime
                    ? SheccColors.dangerRed.withValues(alpha: 0.28)
                    : (isActive ? SheccColors.accentBlue.withValues(alpha: 0.22) : SheccColors.bgCard),
                borderRadius: BorderRadius.circular(8),
                border: isLowTime ? Border.all(color: SheccColors.dangerRed) : null,
              ),
              child: Text(
                _formatClock(ms),
                style: TextStyle(
                  fontFamily: 'monospace',
                  fontWeight: FontWeight.w800,
                  fontSize: 15,
                  color: isLowTime ? SheccColors.dangerRed : SheccColors.textPrimary,
                ),
              ),
            ),
        ],
      ),
    );
  }

  Widget _buildOnlineControls() => Row(
        children: [
          Expanded(
            child: OutlinedButton.icon(
              onPressed: () => _channel?.sink.add(jsonEncode({'type': 'draw_offer'})),
              icon: const Icon(Icons.handshake_outlined, size: 18),
              label: const Text('Draw'),
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: OutlinedButton.icon(
              onPressed: () => _channel?.sink.add(jsonEncode({'type': 'resign'})),
              icon: const Icon(Icons.flag_outlined, size: 18, color: SheccColors.dangerRed),
              label: const Text('Resign', style: TextStyle(color: SheccColors.dangerRed)),
            ),
          ),
        ],
      );

  Widget _buildDrawOfferBanner() => Container(
        margin: const EdgeInsets.only(bottom: 8),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        decoration: BoxDecoration(
          color: SheccColors.accentAmber.withValues(alpha: 0.16),
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: SheccColors.accentAmber),
        ),
        child: Row(
          children: [
            Expanded(child: Text('Draw offered by $_drawOfferBy')),
            ElevatedButton(
              onPressed: () => _channel?.sink.add(jsonEncode({'type': 'draw_accept'})),
              child: const Text('Accept'),
            ),
          ],
        ),
      );

  Widget _buildResultBanner() {
    final targetId = widget.matchId ?? _savedBotGameId;
    final canReview = _reviewData == null && (targetId != null || _movesUci.isNotEmpty);
    final oppMeta = widget.mode == MatchMode.online1v1
        ? (_whiteMeta?['id'] == widget.currentUser['id'] ? _blackMeta : _whiteMeta)
        : null;
    final oppUsername = oppMeta?['username']?.toString();
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text('Result: $_result', style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15)),
                      Text('Ended by $_termination', style: const TextStyle(color: SheccColors.textMuted, fontSize: 12)),
                    ],
                  ),
                ),
                if (canReview)
                  ElevatedButton.icon(
                    onPressed: () async {
                      setState(() => _reviewLoading = true);
                      try {
                        final localRev = await LocalStockfishService.reviewGame(
                          movesUci: List<String>.from(_movesUci),
                          depth: 10,
                          movetimePerMove: 180,
                          initialFen: widget.initialFen,
                        );
                        final r = localRev ?? (targetId != null ? await widget.api.reviewGame(targetId) : null);
                        if (r != null && mounted) setState(() => _reviewData = r);
                      } catch (e) {
                        if (mounted) showCopyableError(context, 'Game Review Failed', e);
                      } finally {
                        if (mounted) setState(() => _reviewLoading = false);
                      }
                    },
                    icon: const Icon(Icons.auto_awesome, size: 16),
                    label: const Text('Game Review'),
                  ),
              ],
            ),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 6,
              children: [
                if (oppUsername != null && oppUsername.isNotEmpty)
                  OutlinedButton.icon(
                    onPressed: () async {
                      try {
                        await widget.api.createChallenge(toUsername: oppUsername, timeControl: '180+0', rated: true);
                        if (mounted) {
                          ScaffoldMessenger.of(context).showSnackBar(
                            SnackBar(content: Text('Rematch challenge sent to $oppUsername!')),
                          );
                        }
                      } catch (e) {
                        if (mounted) {
                          showCopyableError(context, 'Rematch Failed', e);
                        }
                      }
                    },
                    icon: const Icon(Icons.replay, size: 16),
                    label: const Text('Rematch'),
                  ),
                OutlinedButton.icon(
                  onPressed: () async {
                    String textToCopy = 'SHECC Game (${widget.title}) — Result: $_result ($_termination)\nMoves: ${_movesUci.join(' ')}';
                    if (targetId != null) {
                      try {
                        final pgn = await widget.api.getGamePgn(targetId);
                        if (pgn.isNotEmpty) textToCopy = pgn;
                      } catch (_) {}
                    }
                    await Clipboard.setData(ClipboardData(text: textToCopy));
                    if (mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(content: Text('PGN / match summary copied!')),
                      );
                    }
                  },
                  icon: const Icon(Icons.share_outlined, size: 16),
                  label: const Text('Copy PGN'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildGameReviewCard() {
    final plies = (_reviewData?['plies'] as List<dynamic>?) ?? [];
    final wAcc = _reviewData?['white_accuracy'] ?? 0;
    final bAcc = _reviewData?['black_accuracy'] ?? 0;
    final curPly = (_viewPly > 0 && _viewPly <= plies.length) ? plies[_viewPly - 1] : null;
    final lbl = curPly?['label']?.toString();
    final lblColor = lbl != null ? reviewLabelColor(lbl) : SheccColors.textMuted;

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text('Game Analysis Ready', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 13.5)),
                      const SizedBox(height: 2),
                      Text(
                        'White $wAcc%  ·  Black $bAcc%',
                        style: const TextStyle(fontSize: 12, color: SheccColors.textMuted, fontWeight: FontWeight.w600),
                      ),
                    ],
                  ),
                ),
                ElevatedButton.icon(
                  onPressed: () async {
                    final pickedPly = await Navigator.push<int>(
                      context,
                      MaterialPageRoute(
                        builder: (_) => GameReportScreen(
                          title: widget.title,
                          reviewData: _reviewData!,
                          currentPly: _viewPly,
                        ),
                      ),
                    );
                    if (pickedPly != null && mounted) {
                      _rebuildFromUcis(List<String>.from(_movesUci), pickedPly);
                    }
                  },
                  icon: const Icon(Icons.assignment_outlined, size: 16),
                  label: const Text('Full Report'),
                ),
              ],
            ),
            if (curPly != null && lbl != null) ...[
              const SizedBox(height: 8),
              Wrap(
                spacing: 8,
                runSpacing: 4,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                    decoration: BoxDecoration(
                      color: lblColor.withValues(alpha: 0.2),
                      borderRadius: BorderRadius.circular(8),
                      border: Border.all(color: lblColor.withValues(alpha: 0.55)),
                    ),
                    child: Text(
                      '${reviewBadgeGlyph(lbl)} ${curPly['san']} — $lbl',
                      style: TextStyle(fontWeight: FontWeight.w800, fontSize: 12.5, color: lblColor),
                    ),
                  ),
                  Text(
                    'Best: ${curPly['best_uci']} (${curPly['cp_loss']} cp loss)',
                    style: const TextStyle(color: SheccColors.textMuted, fontSize: 11.5),
                  ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildMoveNavigator() {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(10),
        child: Column(
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceEvenly,
              children: [
                IconButton(
                    visualDensity: VisualDensity.compact,
                    constraints: const BoxConstraints(minWidth: 34, minHeight: 36),
                    padding: EdgeInsets.zero,
                    onPressed: _viewPly > 0 ? () => _rebuildFromUcis(List<String>.from(_movesUci), 0) : null,
                    icon: const Icon(Icons.first_page)),
                IconButton(
                    visualDensity: VisualDensity.compact,
                    constraints: const BoxConstraints(minWidth: 34, minHeight: 36),
                    padding: EdgeInsets.zero,
                    onPressed: _viewPly > 0 ? () => _rebuildFromUcis(List<String>.from(_movesUci), _viewPly - 1) : null,
                    icon: const Icon(Icons.chevron_left)),
                Flexible(
                  child: FittedBox(
                    fit: BoxFit.scaleDown,
                    child: Text('Move $_viewPly / ${_movesUci.length}', style: const TextStyle(fontWeight: FontWeight.w700)),
                  ),
                ),
                IconButton(
                    visualDensity: VisualDensity.compact,
                    constraints: const BoxConstraints(minWidth: 34, minHeight: 36),
                    padding: EdgeInsets.zero,
                    onPressed: _viewPly < _movesUci.length ? () => _rebuildFromUcis(List<String>.from(_movesUci), _viewPly + 1) : null,
                    icon: const Icon(Icons.chevron_right)),
                IconButton(
                    visualDensity: VisualDensity.compact,
                    constraints: const BoxConstraints(minWidth: 34, minHeight: 36),
                    padding: EdgeInsets.zero,
                    onPressed: _viewPly < _movesUci.length ? () => _rebuildFromUcis(List<String>.from(_movesUci), _movesUci.length) : null,
                    icon: const Icon(Icons.last_page)),
                IconButton(
                    visualDensity: VisualDensity.compact,
                    constraints: const BoxConstraints(minWidth: 34, minHeight: 36),
                    padding: EdgeInsets.zero,
                    onPressed: () {
                      Clipboard.setData(ClipboardData(text: _game.fen));
                      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('FEN copied')));
                    },
                    icon: const Icon(Icons.copy, size: 18)),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildEvalBarWidget() {
    final cp = _liveEvalCp ?? 0.0;
    final whiteRatio = (0.5 + cp / 1000.0).clamp(0.06, 0.94);
    final label = cp.abs() >= 9000
        ? (cp > 0 ? '+M' : '-M')
        : '${cp >= 0 ? '+' : ''}${(cp / 100.0).toStringAsFixed(1)}';
    return Container(
      margin: const EdgeInsets.only(bottom: 6),
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      decoration: BoxDecoration(
        color: SheccColors.bgPanel,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: SheccColors.border),
      ),
      child: Row(
        children: [
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
            decoration: BoxDecoration(
              color: cp >= 0 ? Colors.white : SheccColors.bgCard,
              borderRadius: BorderRadius.circular(6),
            ),
            child: Text(
              label,
              style: TextStyle(
                fontFamily: 'monospace',
                fontWeight: FontWeight.w900,
                fontSize: 12,
                color: cp >= 0 ? Colors.black : Colors.white,
              ),
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: ClipRRect(
              borderRadius: BorderRadius.circular(6),
              child: SizedBox(
                height: 10,
                child: Row(
                  children: [
                    Flexible(
                      flex: (whiteRatio * 1000).round(),
                      child: Container(color: const Color(0xFFF1F5F9)),
                    ),
                    Flexible(
                      flex: ((1.0 - whiteRatio) * 1000).round(),
                      child: Container(color: const Color(0xFF1E293B)),
                    ),
                  ],
                ),
              ),
            ),
          ),
          if (_analyzingPos)
            const Padding(
              padding: EdgeInsets.only(left: 8),
              child: SizedBox(width: 12, height: 12, child: CircularProgressIndicator(strokeWidth: 2)),
            )
          else if (_liveBestSan != null && widget.mode == MatchMode.analysis)
            Padding(
              padding: const EdgeInsets.only(left: 8),
              child: Text(
                'Best: $_liveBestSan',
                style: const TextStyle(color: SheccColors.accentCyan, fontWeight: FontWeight.w800, fontSize: 11.5),
              ),
            ),
        ],
      ),
    );
  }

  Widget _buildBotRationaleAndFeedbackCard() {
    final isAdminPtm = widget.currentUser['role'] == 'admin' && widget.currentUser['username'] == 'ptm';
    final isPtm = isAdminPtm && (widget.botId == 'ptm_clone' || widget.botId == 'ptm_stronger');
    const votes = [
      ('like_me', '👍 Like Me'),
      ('too_strong', '⚡ Strong'),
      ('too_weak', '🐢 Weak'),
      ('blunder', '⚠ Blunder'),
    ];
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      child: Padding(
        padding: const EdgeInsets.all(10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.psychology_alt, size: 17, color: SheccColors.accentCyan),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(
                    _botRationale ?? '',
                    style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600),
                  ),
                ),
              ],
            ),
            if (isPtm) ...[
              const SizedBox(height: 8),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                children: votes.map((v) {
                  final selected = _feedbackVote == v.$1;
                  return ChoiceChip(
                    selected: selected,
                    visualDensity: VisualDensity.compact,
                    label: Text(v.$2, style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w700)),
                    onSelected: (_) async {
                      setState(() => _feedbackVote = v.$1);
                      try {
                        await widget.api.sendBotFeedback(
                          botId: widget.botId!,
                          vote: v.$1,
                          fen: _game.fen,
                          moveUci: _lastBotMoveUci,
                        );
                      } catch (_) {}
                    },
                  );
                }).toList(),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildPuzzlePanel() {
    final p = _curPuzzle;
    if (p == null) {
      return const Card(
        child: Padding(
          padding: EdgeInsets.all(12),
          child: Text('No mistake puzzles available.'),
        ),
      );
    }
    final total = widget.puzzles?.length ?? 1;
    final cpLoss = (p['cp_loss'] as num?)?.round() ?? 0;
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Wrap(
              spacing: 8,
              runSpacing: 4,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                  decoration: BoxDecoration(
                    color: SheccColors.accentBlue.withValues(alpha: 0.2),
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Text(
                    'Puzzle ${_puzzleIdx + 1}/$total • ${(p['phase'] ?? '').toString().toUpperCase()}',
                    style: const TextStyle(color: SheccColors.accentCyan, fontSize: 11, fontWeight: FontWeight.w800),
                  ),
                ),
                Text(
                  'Blunder: ${p['played_san']} (-$cpLoss cp)',
                  style: const TextStyle(color: SheccColors.dangerRed, fontSize: 11.5, fontWeight: FontWeight.w700),
                ),
              ],
            ),
            const SizedBox(height: 6),
            Text(
              _puzzleStatusText ??
                  'Find the better move as ${(p['turn'] ?? 'white').toString().toUpperCase()} (vs ${p['opponent'] ?? 'opponent'})',
              style: TextStyle(
                fontWeight: FontWeight.w700,
                fontSize: 13,
                color: _puzzleSolved
                    ? SheccColors.onlineGreen
                    : (_puzzleStatusText != null ? SheccColors.accentAmber : SheccColors.textPrimary),
              ),
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: () => setState(() => _puzzleHint = !_puzzleHint),
                    icon: const Icon(Icons.lightbulb_outline, size: 16),
                    label: Text(_puzzleHint ? 'Hide Hint' : 'Hint'),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: () => _loadPuzzleAt(_puzzleIdx),
                    icon: const Icon(Icons.refresh, size: 16),
                    label: const Text('Retry'),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: ElevatedButton.icon(
                    onPressed: () => _loadPuzzleAt(_puzzleIdx + 1),
                    icon: const Icon(Icons.arrow_forward, size: 16),
                    label: const Text('Next'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildEditorPalette() {
    const pieces = ['K', 'Q', 'R', 'B', 'N', 'P', 'k', 'q', 'r', 'b', 'n', 'p', 'ERASE'];
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(10),
        child: Column(
          children: [
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: pieces.map((code) {
                final selected = _editorBrush == code;
                final asset = code == 'ERASE'
                    ? null
                    : 'assets/pieces/${code == code.toUpperCase() ? 'w' : 'b'}${code.toUpperCase()}.png';
                return ChoiceChip(
                  selected: selected,
                  label: asset != null
                      ? Image.asset(asset, width: 24, height: 24)
                      : const Text('Erase', style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700)),
                  onSelected: (_) => setState(() => _editorBrush = code),
                );
              }).toList(),
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: () => setState(() => _game = ch.Chess()),
                    child: const Text('Reset'),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: OutlinedButton(
                    onPressed: () => setState(() => _game.clear()),
                    child: const Text('Clear'),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: ElevatedButton(
                    onPressed: () {
                      Navigator.pushReplacement(
                        context,
                        MaterialPageRoute(
                          builder: (_) => MatchScreen(
                            api: widget.api,
                            mode: MatchMode.analysis,
                            title: 'Analysis (Custom Board)',
                            currentUser: widget.currentUser,
                            initialFen: _game.fen,
                          ),
                        ),
                      );
                    },
                    child: const Text('Analyze'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
