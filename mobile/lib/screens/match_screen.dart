import 'dart:async';
import 'dart:convert';
import 'package:chess/chess.dart' as ch;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../services/api_client.dart';
import '../theme.dart';
import '../widgets/chess_avatar.dart';
import '../widgets/chess_board.dart';

enum MatchMode { online1v1, spectate, bot, offline1v1, analysis, boardEditor, reviewReplay }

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
  });

  @override
  State<MatchScreen> createState() => _MatchScreenState();
}

class _MatchScreenState extends State<MatchScreen> {
  late ch.Chess _game;
  bool _flipped = false;
  bool _autoFlipOffline = false;
  final BoardPalette _palette = BoardPalette.midnight;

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

  // Bot & Review state
  bool _botThinking = false;
  bool _gameSaved = false;
  String? _savedBotGameId;
  Map<String, dynamic>? _reviewData;
  bool _reviewLoading = false;

  // Editor state
  String _editorBrush = 'P';

  @override
  void initState() {
    super.initState();
    _game = widget.initialFen != null ? ch.Chess.fromFEN(widget.initialFen!) : ch.Chess();
    _flipped = widget.humanColor == 'black';

    if (widget.mode == MatchMode.online1v1 || widget.mode == MatchMode.spectate) {
      _connectMatchWs();
    } else if (widget.mode == MatchMode.reviewReplay && widget.reviewGameId != null) {
      _loadReplayAndReview();
    } else if (widget.mode == MatchMode.bot && widget.humanColor == 'black') {
      WidgetsBinding.instance.addPostFrameCallback((_) => _triggerBotMove());
    }
  }

  @override
  void dispose() {
    _clockTimer?.cancel();
    _wsSub?.cancel();
    _channel?.sink.close();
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
  }

  Future<void> _loadReplayAndReview() async {
    setState(() => _reviewLoading = true);
    try {
      final st = await widget.api.getMatchState(widget.reviewGameId!);
      final ucis = (st['moves_uci'] as List<dynamic>?)?.map((e) => e.toString()).toList() ?? [];
      final rev = await widget.api.reviewGame(widget.reviewGameId!);
      if (!mounted) return;
      _rebuildFromUcis(ucis, ucis.length);
      setState(() {
        _reviewData = rev;
        _result = st['result']?.toString() ?? '*';
        _termination = st['termination']?.toString() ?? 'completed';
      });
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Review load failed: $e')));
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
    final san = _game.getHistory().isNotEmpty ? _game.getHistory().last.toString() : uci;

    setState(() {
      _movesUci.add(uci);
      _movesSan.add(san);
      _viewPly = _movesUci.length;
      if (widget.mode == MatchMode.offline1v1 && _autoFlipOffline && !_game.game_over) {
        _flipped = _game.turn == ch.Color.BLACK;
      }
    });

    _checkLocalTermination();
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
          });
          _checkLocalTermination();
        }
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Bot move error: $e')));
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
    }

    final interactive = widget.mode != MatchMode.spectate &&
        widget.mode != MatchMode.reviewReplay &&
        _onlineStatus == 'ongoing' &&
        (_viewPly == _movesUci.length || widget.mode == MatchMode.boardEditor);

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
            onPressed: () => setState(() => _flipped = !_flipped),
            icon: const Icon(Icons.swap_vert_rounded),
            tooltip: 'Flip Board',
          ),
        ],
      ),
      body: Column(
        children: [
          _buildPlayerStrip(isTop: true),
          Expanded(
            child: SingleChildScrollView(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
              child: Column(
                children: [
                  SheccChessBoard(
                    game: _game,
                    flipped: _flipped,
                    interactive: interactive,
                    allowedColor: allowedCol,
                    lastMoveFrom: fromSq,
                    lastMoveTo: toSq,
                    palette: _palette,
                    onMove: widget.mode == MatchMode.boardEditor ? null : _onHumanMove,
                    onSquareTap: widget.mode == MatchMode.boardEditor ? _onEditorSquareTap : null,
                  ),
                  const SizedBox(height: 8),
                  _buildPlayerStrip(isTop: false),
                  const SizedBox(height: 10),
                  if (widget.mode == MatchMode.boardEditor) _buildEditorPalette(),
                  if (_onlineStatus == 'finished') _buildResultBanner(),
                  if (_drawOfferBy != null && widget.mode == MatchMode.online1v1 && _onlineStatus == 'ongoing')
                    _buildDrawOfferBanner(),
                  if (widget.mode == MatchMode.online1v1 && _onlineStatus == 'ongoing')
                    _buildOnlineControls(),
                  if (widget.mode == MatchMode.offline1v1)
                    SwitchListTile(
                      value: _autoFlipOffline,
                      onChanged: (v) => setState(() => _autoFlipOffline = v),
                      title: const Text('Auto-Flip Each Turn', style: TextStyle(fontSize: 13)),
                      dense: true,
                    ),
                  if (_reviewLoading) const LinearProgressIndicator(),
                  if (_reviewData != null) _buildGameReviewCard(),
                  if (widget.mode != MatchMode.boardEditor) _buildMoveNavigator(),
                ],
              ),
            ),
          ),
        ],
      ),
    );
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

    return Container(
      margin: const EdgeInsets.symmetric(horizontal: 12, vertical: 2),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: SheccColors.bgPanel,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(
          color: isActive && _onlineStatus == 'ongoing' ? SheccColors.accentCyan : SheccColors.border,
        ),
      ),
      child: Row(
        children: [
          SheccAvatar(username: name, avatarUrl: av, radius: 16),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              elo != null ? '$name ($elo)' : name,
              style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5),
            ),
          ),
          if (_botThinking && !isActive && widget.mode == MatchMode.bot)
            const Text('Thinking...', style: TextStyle(color: SheccColors.accentCyan, fontSize: 11)),
          if (ms != null)
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
              decoration: BoxDecoration(
                color: isActive ? SheccColors.accentBlue.withValues(alpha: 0.25) : SheccColors.bgCard,
                borderRadius: BorderRadius.circular(8),
              ),
              child: Text(
                _formatClock(ms),
                style: const TextStyle(fontFamily: 'monospace', fontWeight: FontWeight.w800, fontSize: 15),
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
    final canReview = (widget.matchId != null || _savedBotGameId != null) && _reviewData == null;
    final targetId = widget.matchId ?? _savedBotGameId;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Row(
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
            if (canReview && targetId != null)
              ElevatedButton.icon(
                onPressed: () async {
                  setState(() => _reviewLoading = true);
                  try {
                    final r = await widget.api.reviewGame(targetId);
                    if (mounted) setState(() => _reviewData = r);
                  } finally {
                    if (mounted) setState(() => _reviewLoading = false);
                  }
                },
                icon: const Icon(Icons.auto_awesome, size: 16),
                label: const Text('Game Review'),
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
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text('White Accuracy: $wAcc%', style: const TextStyle(fontWeight: FontWeight.w700, color: SheccColors.accentCyan)),
                Text('Black Accuracy: $bAcc%', style: const TextStyle(fontWeight: FontWeight.w700, color: SheccColors.accentAmber)),
              ],
            ),
            if (curPly != null) ...[
              const SizedBox(height: 8),
              Row(
                children: [
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                    decoration: BoxDecoration(
                      color: reviewLabelColor(curPly['label'].toString()).withValues(alpha: 0.2),
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Text(
                      '${reviewBadgeGlyph(curPly['label'].toString())} ${curPly['san']} — ${curPly['label']}',
                      style: TextStyle(
                        fontWeight: FontWeight.w800,
                        color: reviewLabelColor(curPly['label'].toString()),
                      ),
                    ),
                  ),
                  const Spacer(),
                  Text('Best: ${curPly['best_uci']} (${curPly['cp_loss']} cp loss)',
                      style: const TextStyle(color: SheccColors.textMuted, fontSize: 11.5)),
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
                    onPressed: _viewPly > 0 ? () => _rebuildFromUcis(List<String>.from(_movesUci), 0) : null,
                    icon: const Icon(Icons.first_page)),
                IconButton(
                    onPressed: _viewPly > 0 ? () => _rebuildFromUcis(List<String>.from(_movesUci), _viewPly - 1) : null,
                    icon: const Icon(Icons.chevron_left)),
                Text('Move $_viewPly / ${_movesUci.length}', style: const TextStyle(fontWeight: FontWeight.w700)),
                IconButton(
                    onPressed: _viewPly < _movesUci.length ? () => _rebuildFromUcis(List<String>.from(_movesUci), _viewPly + 1) : null,
                    icon: const Icon(Icons.chevron_right)),
                IconButton(
                    onPressed: _viewPly < _movesUci.length ? () => _rebuildFromUcis(List<String>.from(_movesUci), _movesUci.length) : null,
                    icon: const Icon(Icons.last_page)),
                IconButton(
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
