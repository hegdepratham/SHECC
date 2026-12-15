import 'package:flutter/material.dart';
import '../theme.dart';

class SheccAvatar extends StatelessWidget {
  final String username;
  final String? avatarUrl;
  final double radius;
  final bool? isOnline;

  const SheccAvatar({
    super.key,
    required this.username,
    this.avatarUrl,
    this.radius = 22,
    this.isOnline,
  });

  @override
  Widget build(BuildContext context) {
    final initial = username.isNotEmpty ? username[0].toUpperCase() : 'S';
    return Stack(
      clipBehavior: Clip.none,
      children: [
        CircleAvatar(
          radius: radius,
          backgroundColor: SheccColors.accentBlue.withValues(alpha: 0.22),
          backgroundImage:
              (avatarUrl != null && avatarUrl!.isNotEmpty) ? NetworkImage(avatarUrl!) : null,
          child: (avatarUrl == null || avatarUrl!.isEmpty)
              ? Text(
                  initial,
                  style: TextStyle(
                    color: SheccColors.accentCyan,
                    fontWeight: FontWeight.w800,
                    fontSize: radius * 0.82,
                  ),
                )
              : null,
        ),
        if (isOnline != null)
          Positioned(
            right: -1,
            bottom: -1,
            child: Container(
              width: radius * 0.56,
              height: radius * 0.56,
              decoration: BoxDecoration(
                color: isOnline! ? SheccColors.onlineGreen : const Color(0xFF475569),
                shape: BoxShape.circle,
                border: Border.all(color: SheccColors.bgPanel, width: 2),
              ),
            ),
          ),
      ],
    );
  }
}
