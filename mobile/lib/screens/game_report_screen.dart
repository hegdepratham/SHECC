import 'package:flutter/material.dart';

import '../theme.dart';

class GameReportScreen extends StatelessWidget {
  final String title;
  final Map<String, dynamic> reviewData;
  final int currentPly;

  const GameReportScreen({
    super.key,
    required this.title,
    required this.reviewData,
    required this.currentPly,
  });

  static const _labelsOrder = [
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

  @override
  Widget build(BuildContext context) {
    final plies = (reviewData['plies'] as List<dynamic>?) ?? [];
    final wAcc = reviewData['white_accuracy'] ?? 0;
    final bAcc = reviewData['black_accuracy'] ?? 0;
    final wAcpl = reviewData['white_acpl'] ?? 0;
    final bAcpl = reviewData['black_acpl'] ?? 0;
    final summary = (reviewData['summary'] as Map?) ?? {};

    final wMap = <String, int>{};
    final bMap = <String, int>{};
    if (summary['white'] is Map && summary['black'] is Map) {
      for (final l in _labelsOrder) {
        wMap[l] = (summary['white'][l] as num?)?.toInt() ?? 0;
        bMap[l] = (summary['black'][l] as num?)?.toInt() ?? 0;
      }
    } else {
      for (final p in plies) {
        final lbl = p['label']?.toString() ?? 'Good';
        final col = p['color']?.toString().toLowerCase() ?? 'white';
        if (col == 'white') {
          wMap[lbl] = (wMap[lbl] ?? 0) + 1;
        } else {
          bMap[lbl] = (bMap[lbl] ?? 0) + 1;
        }
      }
    }

    // Build White-POV evaluation series for the Eval Graph
    final evalSeries = <double>[0.0];
    for (final p in plies) {
      final rawAfter = (p['cp_after'] as num?)?.toDouble() ?? 0.0;
      final isWhite = (p['color']?.toString().toLowerCase() ?? 'white') == 'white';
      evalSeries.add(isWhite ? rawAfter : -rawAfter);
    }

    // Top 3 Key Moments (largest cp loss / Brilliant / Great)
    final keyMoments = <({int plyIndex, dynamic ply, double cpLoss})>[];
    for (var i = 0; i < plies.length; i++) {
      final p = plies[i];
      final lbl = p['label']?.toString() ?? 'Good';
      final cpl = (p['cp_loss'] as num?)?.toDouble() ?? 0.0;
      if (lbl == 'Blunder' || lbl == 'Miss' || lbl == 'Mistake' || lbl == 'Brilliant' || lbl == 'Great') {
        keyMoments.add((plyIndex: i + 1, ply: p, cpLoss: cpl));
      }
    }
    keyMoments.sort((a, b) => b.cpLoss.compareTo(a.cpLoss));
    final topMoments = keyMoments.take(4).toList();

    final moveRows = <Widget>[];
    for (var i = 0; i < plies.length; i += 2) {
      final moveNo = (i ~/ 2) + 1;
      final wp = plies[i];
      final bp = (i + 1 < plies.length) ? plies[i + 1] : null;
      moveRows.add(
        Container(
          decoration: const BoxDecoration(
            border: Border(bottom: BorderSide(color: SheccColors.border, width: 0.6)),
          ),
          padding: const EdgeInsets.symmetric(vertical: 4),
          child: Row(
            children: [
              SizedBox(
                width: 34,
                child: Text(
                  '$moveNo.',
                  style: const TextStyle(color: SheccColors.textMuted, fontWeight: FontWeight.w700, fontSize: 12),
                ),
              ),
              Expanded(child: _moveCell(context, wp, i + 1)),
              const SizedBox(width: 8),
              Expanded(child: bp != null ? _moveCell(context, bp, i + 2) : const SizedBox.shrink()),
            ],
          ),
        ),
      );
    }

    return Scaffold(
      appBar: AppBar(
        title: Text('Game Report · $title', overflow: TextOverflow.ellipsis),
      ),
      body: ListView(
        padding: const EdgeInsets.all(14),
        children: [
          Row(
            children: [
              Expanded(
                child: Container(
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: SheccColors.textPrimary,
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(color: SheccColors.accentBlue, width: 1.5),
                  ),
                  child: Column(
                    children: [
                      const Text('WHITE ACCURACY', style: TextStyle(fontSize: 10.5, fontWeight: FontWeight.w800, color: Color(0xFF4A3828), letterSpacing: 0.5)),
                      const SizedBox(height: 4),
                      Text('$wAcc%', style: const TextStyle(fontSize: 28, fontWeight: FontWeight.w900, color: Color(0xFF161210))),
                      Text('Avg loss: $wAcpl cp', style: const TextStyle(fontSize: 11, color: Color(0xFF5A493A))),
                    ],
                  ),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Container(
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: SheccColors.bgCard,
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(color: SheccColors.border, width: 1.5),
                  ),
                  child: Column(
                    children: [
                      const Text('BLACK ACCURACY', style: TextStyle(fontSize: 10.5, fontWeight: FontWeight.w800, color: SheccColors.textMuted, letterSpacing: 0.5)),
                      const SizedBox(height: 4),
                      Text('$bAcc%', style: const TextStyle(fontSize: 28, fontWeight: FontWeight.w900, color: SheccColors.textPrimary)),
                      Text('Avg loss: $bAcpl cp', style: const TextStyle(fontSize: 11, color: SheccColors.textMuted)),
                    ],
                  ),
                ),
              ),
            ],
          ),
          if (evalSeries.length > 2) ...[
            const SizedBox(height: 12),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('Evaluation Graph', style: TextStyle(fontSize: 14.5, fontWeight: FontWeight.w800)),
                    const SizedBox(height: 8),
                    ClipRRect(
                      borderRadius: BorderRadius.circular(8),
                      child: SizedBox(
                        height: 92,
                        width: double.infinity,
                        child: CustomPaint(
                          painter: _EvalGraphPainter(
                            evals: evalSeries,
                            currentPly: currentPly.clamp(0, evalSeries.length - 1),
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
          if (topMoments.isNotEmpty) ...[
            const SizedBox(height: 12),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('Key Moments (Tap to Jump)', style: TextStyle(fontSize: 14.5, fontWeight: FontWeight.w800)),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 6,
                      runSpacing: 6,
                      children: topMoments.map((m) {
                        final lbl = m.ply['label']?.toString() ?? 'Good';
                        final col = reviewLabelColor(lbl);
                        final moveNo = ((m.plyIndex - 1) ~/ 2) + 1;
                        final sideDots = (m.plyIndex - 1).isEven ? '.' : '...';
                        return ActionChip(
                          avatar: CircleAvatar(
                            backgroundColor: col,
                            radius: 9,
                            child: Text(
                              reviewBadgeGlyph(lbl),
                              style: const TextStyle(fontSize: 7.5, color: Colors.white, fontWeight: FontWeight.w900),
                            ),
                          ),
                          label: Text(
                            '$moveNo$sideDots ${m.ply['san']} ($lbl)',
                            style: const TextStyle(fontSize: 11.5, fontWeight: FontWeight.w700),
                          ),
                          onPressed: () => Navigator.pop(context, m.plyIndex),
                        );
                      }).toList(),
                    ),
                  ],
                ),
              ),
            ),
          ],
          const SizedBox(height: 12),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text('Classification Breakdown', style: TextStyle(fontSize: 15, fontWeight: FontWeight.w800)),
                  const SizedBox(height: 8),
                  ..._labelsOrder.map((lbl) {
                    final col = reviewLabelColor(lbl);
                    return Padding(
                      padding: const EdgeInsets.symmetric(vertical: 3.5),
                      child: Row(
                        children: [
                          SizedBox(
                            width: 34,
                            child: Text(
                              '${wMap[lbl] ?? 0}',
                              textAlign: TextAlign.center,
                              style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13),
                            ),
                          ),
                          Expanded(
                            child: Row(
                              mainAxisAlignment: MainAxisAlignment.center,
                              children: [
                                Container(
                                  width: 20,
                                  height: 20,
                                  alignment: Alignment.center,
                                  decoration: BoxDecoration(color: col, shape: BoxShape.circle),
                                  child: Text(
                                    reviewBadgeGlyph(lbl),
                                    style: const TextStyle(color: Colors.white, fontSize: 9, fontWeight: FontWeight.w900),
                                  ),
                                ),
                                const SizedBox(width: 8),
                                SizedBox(
                                  width: 84,
                                  child: Text(lbl, style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: col)),
                                ),
                              ],
                            ),
                          ),
                          SizedBox(
                            width: 34,
                            child: Text(
                              '${bMap[lbl] ?? 0}',
                              textAlign: TextAlign.center,
                              style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13),
                            ),
                          ),
                        ],
                      ),
                    );
                  }),
                ],
              ),
            ),
          ),
          const SizedBox(height: 12),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text('All Moves (Tap to Jump on Board)', style: TextStyle(fontSize: 15, fontWeight: FontWeight.w800)),
                  const SizedBox(height: 8),
                  if (moveRows.isEmpty)
                    const Text('No moves analyzed.', style: TextStyle(color: SheccColors.textMuted))
                  else
                    ...moveRows,
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _moveCell(BuildContext context, dynamic ply, int plyIndex) {
    final lbl = ply['label']?.toString() ?? 'Good';
    final col = reviewLabelColor(lbl);
    final isCurrent = plyIndex == currentPly;
    return InkWell(
      borderRadius: BorderRadius.circular(8),
      onTap: () => Navigator.pop(context, plyIndex),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
        decoration: BoxDecoration(
          color: isCurrent ? col.withValues(alpha: 0.25) : SheccColors.bgPanel,
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: isCurrent ? col : SheccColors.border),
        ),
        child: Row(
          children: [
            Container(
              width: 18,
              height: 18,
              alignment: Alignment.center,
              decoration: BoxDecoration(color: col, shape: BoxShape.circle),
              child: Text(
                reviewBadgeGlyph(lbl),
                style: const TextStyle(color: Colors.white, fontSize: 8.5, fontWeight: FontWeight.w900),
              ),
            ),
            const SizedBox(width: 6),
            Expanded(
              child: Text(
                ply['san']?.toString() ?? '',
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 12.5),
              ),
            ),
            Text(
              '${ply['cp_loss']} cp',
              style: const TextStyle(fontSize: 10, color: SheccColors.textMuted),
            ),
          ],
        ),
      ),
    );
  }
}

class _EvalGraphPainter extends CustomPainter {
  final List<double> evals;
  final int currentPly;

  _EvalGraphPainter({required this.evals, required this.currentPly});

  @override
  void paint(Canvas canvas, Size size) {
    final midY = size.height / 2;
    canvas.drawRect(
      Offset.zero & size,
      Paint()..color = SheccColors.bgInput,
    );

    final whiteFill = Path()..moveTo(0, midY);
    final strokePath = Path();
    for (var i = 0; i < evals.length; i++) {
      final x = (i / (evals.length - 1)) * size.width;
      final clamped = evals[i].clamp(-700.0, 700.0) / 700.0;
      final y = midY - clamped * (midY - 6);
      whiteFill.lineTo(x, y);
      if (i == 0) {
        strokePath.moveTo(x, y);
      } else {
        strokePath.lineTo(x, y);
      }
    }
    whiteFill.lineTo(size.width, midY);
    whiteFill.close();
    canvas.drawPath(
      whiteFill,
      Paint()..color = SheccColors.textPrimary.withValues(alpha: 0.78),
    );

    canvas.drawLine(
      Offset(0, midY),
      Offset(size.width, midY),
      Paint()
        ..color = SheccColors.border
        ..strokeWidth = 1,
    );
    canvas.drawPath(
      strokePath,
      Paint()
        ..color = SheccColors.accentBlue
        ..strokeWidth = 1.8
        ..style = PaintingStyle.stroke,
    );

    if (currentPly >= 0 && currentPly < evals.length) {
      final cx = (currentPly / (evals.length - 1)) * size.width;
      canvas.drawLine(
        Offset(cx, 0),
        Offset(cx, size.height),
        Paint()
          ..color = SheccColors.accentAmber
          ..strokeWidth = 1.5,
      );
    }
  }

  @override
  bool shouldRepaint(covariant _EvalGraphPainter old) =>
      old.evals != evals || old.currentPly != currentPly;
}
