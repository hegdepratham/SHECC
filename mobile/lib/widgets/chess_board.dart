import 'dart:math' as math;
import 'package:chess/chess.dart' as ch;
import 'package:flutter/material.dart';
import '../theme.dart';

String? pieceAssetPath(ch.Piece? p) {
  if (p == null) return null;
  final prefix = p.color == ch.Color.WHITE ? 'w' : 'b';
  final letter = p.type.name.toUpperCase();
  return 'assets/pieces/$prefix$letter.png';
}

class SheccChessBoard extends StatefulWidget {
  final ch.Chess game;
  final bool flipped;
  final bool interactive;
  final ch.Color? allowedColor; // null = both colors allowed (offline/analysis)
  final String? lastMoveFrom;
  final String? lastMoveTo;
  final String? premoveFrom;
  final String? premoveTo;
  final String? arrowFrom;
  final String? arrowTo;
  final Color arrowColor;
  final String? badgeSquare;
  final String? badgeGlyph;
  final Color? badgeColor;
  final BoardPalette palette;
  final void Function(String from, String to, String? promotion)? onMove;
  final void Function(String from, String to)? onPremove;
  final void Function(String square)? onSquareTap;

  const SheccChessBoard({
    super.key,
    required this.game,
    this.flipped = false,
    this.interactive = true,
    this.allowedColor,
    this.lastMoveFrom,
    this.lastMoveTo,
    this.premoveFrom,
    this.premoveTo,
    this.arrowFrom,
    this.arrowTo,
    this.arrowColor = SheccColors.accentCyan,
    this.badgeSquare,
    this.badgeGlyph,
    this.badgeColor,
    this.palette = BoardPalette.midnight,
    this.onMove,
    this.onPremove,
    this.onSquareTap,
  });

  @override
  State<SheccChessBoard> createState() => _SheccChessBoardState();
}

class _SheccChessBoardState extends State<SheccChessBoard> {
  String? _selectedSq;
  Set<String> _legalTargets = {};

  @override
  void didUpdateWidget(covariant SheccChessBoard oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.game.fen != widget.game.fen) {
      _selectedSq = null;
      _legalTargets = {};
    }
  }

  String _rcToSq(int row, int col) {
    const files = 'abcdefgh';
    final fIdx = widget.flipped ? (7 - col) : col;
    final rankNum = widget.flipped ? (row + 1) : (8 - row);
    return '${files[fIdx]}$rankNum';
  }

  String? _inCheckSquare() {
    if (!widget.game.in_check) return null;
    for (var r = 0; r < 8; r++) {
      for (var c = 0; c < 8; c++) {
        final sq = _rcToSq(r, c);
        final p = widget.game.get(sq);
        if (p != null && p.type == ch.PieceType.KING && p.color == widget.game.turn) {
          return sq;
        }
      }
    }
    return null;
  }

  Future<void> _handleSquareTap(String sq) async {
    if (widget.onSquareTap != null) {
      widget.onSquareTap!(sq);
      return;
    }
    if (!widget.interactive || widget.onMove == null) return;
    if (widget.allowedColor != null && widget.game.turn != widget.allowedColor) {
      if (widget.onPremove == null) return;
      final tapped = widget.game.get(sq);
      if (_selectedSq != null) {
        if (_selectedSq == sq) {
          setState(() {
            _selectedSq = null;
            _legalTargets = {};
          });
          return;
        }
        if (tapped != null && tapped.color == widget.allowedColor) {
          setState(() {
            _selectedSq = sq;
            _legalTargets = {};
          });
          return;
        }
        final from = _selectedSq!;
        setState(() {
          _selectedSq = null;
          _legalTargets = {};
        });
        widget.onPremove!(from, sq);
        return;
      }
      if (tapped != null && tapped.color == widget.allowedColor) {
        setState(() {
          _selectedSq = sq;
          _legalTargets = {};
        });
      }
      return;
    }

    if (_selectedSq != null && _legalTargets.contains(sq)) {
      final from = _selectedSq!;
      final piece = widget.game.get(from);
      String? promo;
      final isPromo = piece != null &&
          piece.type == ch.PieceType.PAWN &&
          ((piece.color == ch.Color.WHITE && sq.endsWith('8')) ||
              (piece.color == ch.Color.BLACK && sq.endsWith('1')));
      if (isPromo) {
        promo = await _askPromotion(piece.color);
        if (promo == null) return;
      }
      setState(() {
        _selectedSq = null;
        _legalTargets = {};
      });
      widget.onMove!(from, sq, promo);
      return;
    }

    final p = widget.game.get(sq);
    if (p != null && p.color == widget.game.turn) {
      final moves = widget.game.generate_moves({'square': sq});
      setState(() {
        _selectedSq = sq;
        _legalTargets = moves.map((m) => m.toAlgebraic).toSet();
      });
    } else {
      setState(() {
        _selectedSq = null;
        _legalTargets = {};
      });
    }
  }

  Future<String?> _askPromotion(ch.Color col) {
    final prefix = col == ch.Color.WHITE ? 'w' : 'b';
    return showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: SheccColors.bgCard,
        title: const Text('Promote Pawn'),
        content: Row(
          mainAxisAlignment: MainAxisAlignment.spaceEvenly,
          children: ['q', 'r', 'b', 'n'].map((sym) {
            return InkWell(
              onTap: () => Navigator.pop(ctx, sym),
              borderRadius: BorderRadius.circular(10),
              child: Container(
                padding: const EdgeInsets.all(8),
                decoration: BoxDecoration(
                  color: SheccColors.bgPanel,
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: SheccColors.border),
                ),
                child: Image.asset(
                  'assets/pieces/$prefix${sym.toUpperCase()}.png',
                  width: 42,
                  height: 42,
                ),
              ),
            );
          }).toList(),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final checkSq = _inCheckSquare();
    return AspectRatio(
      aspectRatio: 1,
      child: Container(
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: SheccColors.border, width: 2),
        ),
        clipBehavior: Clip.antiAlias,
        child: RepaintBoundary(
          child: Stack(
            fit: StackFit.expand,
            children: [
            GridView.builder(
              physics: const NeverScrollableScrollPhysics(),
              padding: EdgeInsets.zero,
              itemCount: 64,
              gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(crossAxisCount: 8),
              itemBuilder: (ctx, idx) {
                final row = idx ~/ 8;
                final col = idx % 8;
                final sq = _rcToSq(row, col);
                final fileIdx = 'abcdefgh'.indexOf(sq[0]);
                final rankIdx = int.parse(sq[1]) - 1;
                final isLight = (fileIdx + rankIdx) % 2 == 1;

                Color bg = isLight ? widget.palette.light : widget.palette.dark;
                final isHighlighted = sq == _selectedSq ||
                    sq == widget.lastMoveFrom ||
                    sq == widget.lastMoveTo;
                if (isHighlighted) {
                  bg = isLight ? widget.palette.highlightLight : widget.palette.highlightDark;
                }
                if (sq == widget.premoveFrom || sq == widget.premoveTo) {
                  bg = Color.alphaBlend(
                    const Color(0xFF3B82F6).withValues(alpha: 0.48),
                    bg,
                  );
                }
                if (sq == checkSq) {
                  bg = SheccColors.dangerRed.withValues(alpha: 0.85);
                }

                final piece = widget.game.get(sq);
                final asset = pieceAssetPath(piece);
                final isTarget = _legalTargets.contains(sq);

                return GestureDetector(
                  onTap: () => _handleSquareTap(sq),
                  child: Container(
                    color: bg,
                    child: Stack(
                      children: [
                        if (col == 0)
                          Positioned(
                            left: 2,
                            top: 1,
                            child: Text(
                              sq[1],
                              style: TextStyle(
                                fontSize: 8.5,
                                fontWeight: FontWeight.w700,
                                color: isLight ? widget.palette.dark : widget.palette.light,
                              ),
                            ),
                          ),
                        if (row == 7)
                          Positioned(
                            right: 2,
                            bottom: 1,
                            child: Text(
                              sq[0],
                              style: TextStyle(
                                fontSize: 8.5,
                                fontWeight: FontWeight.w700,
                                color: isLight ? widget.palette.dark : widget.palette.light,
                              ),
                            ),
                          ),
                        if (asset != null)
                          Center(
                            child: Padding(
                              padding: const EdgeInsets.all(2.5),
                              child: Image.asset(
                                asset,
                                fit: BoxFit.contain,
                                gaplessPlayback: true,
                                cacheWidth: 160,
                                filterQuality: FilterQuality.medium,
                              ),
                            ),
                          ),
                        if (isTarget)
                          Center(
                            child: Container(
                              width: piece != null ? 36 : 12,
                              height: piece != null ? 36 : 12,
                              decoration: BoxDecoration(
                                shape: BoxShape.circle,
                                color: piece != null
                                    ? Colors.transparent
                                    : Colors.black.withValues(alpha: 0.24),
                                border: piece != null
                                    ? Border.all(color: Colors.black.withValues(alpha: 0.35), width: 3.5)
                                    : null,
                              ),
                            ),
                          ),
                        if (sq == widget.badgeSquare && widget.badgeGlyph != null && widget.badgeColor != null)
                          Positioned(
                            right: 1,
                            top: 1,
                            child: Container(
                              width: 17,
                              height: 17,
                              alignment: Alignment.center,
                              decoration: BoxDecoration(
                                color: widget.badgeColor,
                                shape: BoxShape.circle,
                                border: Border.all(color: Colors.white, width: 1.2),
                                boxShadow: [
                                  BoxShadow(
                                    color: Colors.black.withValues(alpha: 0.35),
                                    blurRadius: 2,
                                  ),
                                ],
                              ),
                              child: Text(
                                widget.badgeGlyph!,
                                style: const TextStyle(
                                  color: Colors.white,
                                  fontSize: 8.5,
                                  fontWeight: FontWeight.w900,
                                  height: 1,
                                ),
                              ),
                            ),
                          ),
                      ],
                    ),
                  ),
                );
              },
            ),
            if (widget.arrowFrom != null && widget.arrowTo != null)
              IgnorePointer(
                child: CustomPaint(
                  painter: _BoardArrowPainter(
                    fromSq: widget.arrowFrom!,
                    toSq: widget.arrowTo!,
                    flipped: widget.flipped,
                    color: widget.arrowColor,
                  ),
                ),
              ),
          ],
          ),
        ),
      ),
    );
  }
}

class _BoardArrowPainter extends CustomPainter {
  final String fromSq;
  final String toSq;
  final bool flipped;
  final Color color;

  _BoardArrowPainter({
    required this.fromSq,
    required this.toSq,
    required this.flipped,
    required this.color,
  });

  Offset _centerFor(String sq, Size size) {
    if (sq.length < 2) return Offset.zero;
    final f = 'abcdefgh'.indexOf(sq[0]);
    final r = int.tryParse(sq[1]);
    if (f < 0 || r == null) return Offset.zero;
    final col = flipped ? (7 - f) : f;
    final row = flipped ? (r - 1) : (8 - r);
    final cell = size.width / 8.0;
    return Offset((col + 0.5) * cell, (row + 0.5) * cell);
  }

  @override
  void paint(Canvas canvas, Size size) {
    final start = _centerFor(fromSq, size);
    final end = _centerFor(toSq, size);
    if ((end - start).distance < 4) return;

    final dir = (end - start) / (end - start).distance;
    final shortenedEnd = end - dir * (size.width / 32.0);
    final paint = Paint()
      ..color = color.withValues(alpha: 0.82)
      ..strokeWidth = size.width * 0.024
      ..strokeCap = StrokeCap.round
      ..style = PaintingStyle.stroke;
    canvas.drawLine(start, shortenedEnd, paint);

    final angle = math.atan2(dir.dy, dir.dx);
    final headLen = size.width * 0.048;
    final p1 = end - Offset(math.cos(angle - 0.52), math.sin(angle - 0.52)) * headLen;
    final p2 = end - Offset(math.cos(angle + 0.52), math.sin(angle + 0.52)) * headLen;
    final head = Path()
      ..moveTo(end.dx, end.dy)
      ..lineTo(p1.dx, p1.dy)
      ..lineTo(p2.dx, p2.dy)
      ..close();
    canvas.drawPath(
      head,
      Paint()
        ..color = color.withValues(alpha: 0.90)
        ..style = PaintingStyle.fill,
    );
  }

  @override
  bool shouldRepaint(covariant _BoardArrowPainter old) =>
      old.fromSq != fromSq || old.toSq != toSq || old.flipped != flipped || old.color != color;
}
