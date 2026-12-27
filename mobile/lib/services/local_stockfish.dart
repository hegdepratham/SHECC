import 'dart:io';
import 'dart:math' as math;

import 'package:chess/chess.dart' as ch;
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

/// Runs bundled Stockfish 13 NNUE directly on Android arm64-v8a via MethodChannel.
/// Zero network needed, zero HTTP 502s, ~3450 Elo offline analysis.
class LocalStockfishService {
  static const MethodChannel _ch = MethodChannel('shecc/stockfish');
  static bool? _availableCache;

  static Future<bool> isAvailable() async {
    if (_availableCache != null) return _availableCache!;
    if (kIsWeb || !Platform.isAndroid) {
      _availableCache = false;
      return false;
    }
    try {
      final ok = await _ch.invokeMethod<bool>('isAvailable').timeout(const Duration(milliseconds: 500));
      _availableCache = ok == true;
    } catch (_) {
      _availableCache = false;
    }
    return _availableCache!;
  }

  /// Stops the background Stockfish 13 process to immediately free RAM & battery.
  static Future<void> stop() async {
    if (kIsWeb || !Platform.isAndroid) return;
    try {
      await _ch.invokeMethod<bool>('stop').timeout(const Duration(milliseconds: 500));
    } catch (_) {}
  }

  static Future<Map<String, dynamic>?> analysePosition({
    required String fen,
    int depth = 12,
    int movetime = 450,
  }) async {
    if (!await isAvailable()) return null;
    try {
      final raw = await _ch.invokeMethod<Map>('analyse', {
        'fen': fen,
        'depth': depth,
        'multipv': 1,
        'movetime': movetime,
      });
      if (raw == null) return null;
      final board = ch.Chess.fromFEN(fen);
      final isWhiteTurn = board.turn == ch.Color.WHITE;
      final lines = (raw['lines'] as List?) ?? [];
      final first = lines.isNotEmpty ? Map<String, dynamic>.from(lines.first as Map) : null;
      final bestUci = (first?['uci']?.toString() ?? raw['bestmove']?.toString() ?? '').trim();
      final sideCp = (first?['cp'] as num?)?.toDouble() ?? 0.0;
      final whiteCp = isWhiteTurn ? sideCp : -sideCp;
      String? bestSan;
      if (bestUci.length >= 4) {
        final ok = board.move({
          'from': bestUci.substring(0, 2),
          'to': bestUci.substring(2, 4),
          if (bestUci.length > 4) 'promotion': bestUci.substring(4, 5),
        });
        if (ok && board.getHistory().isNotEmpty) {
          bestSan = board.getHistory().last.toString();
        }
      }
      return {
        'eval_cp': double.parse(whiteCp.toStringAsFixed(1)),
        'best_uci': bestUci.isNotEmpty ? bestUci : null,
        'best_san': bestSan,
        'depth': (raw['depth'] as num?)?.toInt() ?? depth,
        'source': 'sf13_local',
      };
    } catch (_) {
      return null;
    }
  }

  static double _cpToWinPct(double cp) {
    final c = cp.clamp(-2000.0, 2000.0);
    return 50.0 + 50.0 * (2.0 / (1.0 + math.exp(-0.00368208 * c)) - 1.0);
  }

  static Future<Map<String, dynamic>?> reviewGame({
    required List<String> movesUci,
    int depth = 10,
    int movetimePerMove = 180,
    String? initialFen,
  }) async {
    if (!await isAvailable() || movesUci.isEmpty) return null;
    try {
      final board = initialFen != null ? ch.Chess.fromFEN(initialFen) : ch.Chess();
      final pliesOut = <Map<String, dynamic>>[];
      final wCpls = <double>[];
      final bCpls = <double>[];
      final wWls = <double>[];
      final bWls = <double>[];
      const labelsOrder = [
        'Brilliant',
        'Great',
        'Best',
        'Excellent',
        'Good',
        'Inaccuracy',
        'Mistake',
        'Miss',
        'Blunder',
      ];
      final wCounts = {for (final l in labelsOrder) l: 0};
      final bCounts = {for (final l in labelsOrder) l: 0};
      bool prevOppBlunder = false;

      for (var plyIdx = 0; plyIdx < movesUci.length; plyIdx++) {
        final uci = movesUci[plyIdx];
        if (uci.length < 4) break;
        final isWhite = board.turn == ch.Color.WHITE;
        final fenBefore = board.fen;

        final raw = await _ch.invokeMethod<Map>('analyse', {
          'fen': fenBefore,
          'depth': depth,
          'multipv': 2,
          'movetime': movetimePerMove,
        });

        final mvOk = board.move({
          'from': uci.substring(0, 2),
          'to': uci.substring(2, 4),
          if (uci.length > 4) 'promotion': uci.substring(4, 5),
        });
        if (!mvOk) break;
        final san = board.getHistory().isNotEmpty ? board.getHistory().last.toString() : uci;

        final lines = ((raw?['lines'] as List?) ?? [])
            .map((e) => Map<String, dynamic>.from(e as Map))
            .toList();
        if (lines.isEmpty) {
          pliesOut.add({
            'ply': plyIdx,
            'color': isWhite ? 'white' : 'black',
            'uci': uci,
            'san': san,
            'best_uci': uci,
            'cp_before': 0.0,
            'cp_after': 0.0,
            'cp_loss': 0.0,
            'win_loss': 0.0,
            'label': 'Best',
          });
          continue;
        }

        lines.sort((a, b) => ((b['cp'] as num?)?.toDouble() ?? 0).compareTo((a['cp'] as num?)?.toDouble() ?? 0));
        final bestUci = lines.first['uci']?.toString() ?? uci;
        final bestCp = (lines.first['cp'] as num?)?.toDouble() ?? 0.0;
        final secondCp = lines.length > 1 ? ((lines[1]['cp'] as num?)?.toDouble() ?? bestCp - 200.0) : bestCp - 200.0;

        double? playedCp;
        for (final ln in lines) {
          if (ln['uci']?.toString() == uci) {
            playedCp = (ln['cp'] as num?)?.toDouble();
            break;
          }
        }
        if (playedCp == null) {
          final rawAfter = await _ch.invokeMethod<Map>('analyse', {
            'fen': board.fen,
            'depth': math.max(1, depth - 1),
            'multipv': 1,
            'movetime': (movetimePerMove * 0.6).round(),
          });
          final aLines = (rawAfter?['lines'] as List?) ?? [];
          if (aLines.isNotEmpty) {
            final oppCp = ((aLines.first as Map)['cp'] as num?)?.toDouble() ?? 0.0;
            playedCp = -oppCp;
          }
        }
        playedCp ??= bestCp - 180.0;

        final cpLoss = (bestCp - playedCp).clamp(0.0, 1000.0);
        final winBefore = _cpToWinPct(bestCp);
        final winAfter = _cpToWinPct(playedCp);
        final winSecond = _cpToWinPct(secondCp);
        final winLoss = math.max(0.0, winBefore - winAfter);
        final secondGap = math.max(0.0, winBefore - winSecond);

        String label;
        if (uci == bestUci && secondGap >= 10.0 && lines.length > 1) {
          label = 'Great';
        } else if (uci == bestUci || winLoss <= 0.5) {
          label = 'Best';
        } else if (winLoss <= 5.0) {
          label = 'Excellent';
        } else if (winLoss <= 10.0) {
          label = 'Good';
        } else if (prevOppBlunder && winLoss > 15.0) {
          label = 'Miss';
        } else if (winLoss <= 15.0) {
          label = 'Inaccuracy';
        } else if (winLoss <= 25.0) {
          label = 'Mistake';
        } else {
          label = 'Blunder';
        }

        pliesOut.add({
          'ply': plyIdx,
          'color': isWhite ? 'white' : 'black',
          'uci': uci,
          'san': san,
          'best_uci': bestUci,
          'cp_before': double.parse(bestCp.toStringAsFixed(1)),
          'cp_after': double.parse(playedCp.toStringAsFixed(1)),
          'cp_loss': double.parse(cpLoss.toStringAsFixed(1)),
          'win_loss': double.parse(winLoss.toStringAsFixed(2)),
          'label': label,
        });
        if (isWhite) {
          wCpls.add(cpLoss);
          wWls.add(winLoss);
          wCounts[label] = (wCounts[label] ?? 0) + 1;
        } else {
          bCpls.add(cpLoss);
          bWls.add(winLoss);
          bCounts[label] = (bCounts[label] ?? 0) + 1;
        }
        prevOppBlunder = winLoss >= 20.0;
      }

      double avg(List<double> xs) => xs.isEmpty ? 0.0 : xs.reduce((a, b) => a + b) / xs.length;
      double acc(List<double> wls) {
        if (wls.isEmpty) return 100.0;
        final v = 103.1668 * math.exp(-0.04354 * avg(wls)) - 3.1669;
        return double.parse(v.clamp(0.0, 100.0).toStringAsFixed(1));
      }

      return {
        'white_acpl': double.parse(avg(wCpls).toStringAsFixed(1)),
        'black_acpl': double.parse(avg(bCpls).toStringAsFixed(1)),
        'white_accuracy': acc(wWls),
        'black_accuracy': acc(bWls),
        'summary': {'white': wCounts, 'black': bCounts},
        'plies': pliesOut,
        'source': 'sf13_local',
      };
    } catch (_) {
      return null;
    }
  }
}
