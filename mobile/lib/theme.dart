import 'package:flutter/material.dart';

class SheccColors {
  static const Color bgMain = Color(0xFF0D1117);
  static const Color bgPanel = Color(0xFF141B24);
  static const Color bgCard = Color(0xFF1B2432);
  static const Color bgInput = Color(0xFF0A0E14);
  static const Color border = Color(0xFF293548);
  static const Color textPrimary = Color(0xFFF1F5F9);
  static const Color textMuted = Color(0xFF94A3B8);
  static const Color accentBlue = Color(0xFF3B82F6);
  static const Color accentCyan = Color(0xFF38BDF8);
  static const Color accentAmber = Color(0xFFF59E0B);
  static const Color onlineGreen = Color(0xFF10B981);
  static const Color dangerRed = Color(0xFFEF4444);
}

class BoardPalette {
  final String name;
  final Color light;
  final Color dark;
  final Color highlightLight;
  final Color highlightDark;

  const BoardPalette({
    required this.name,
    required this.light,
    required this.dark,
    required this.highlightLight,
    required this.highlightDark,
  });

  static const midnight = BoardPalette(
    name: 'Midnight',
    light: Color(0xFFDCE4EF),
    dark: Color(0xFF4D6480),
    highlightLight: Color(0xFFFDE68A),
    highlightDark: Color(0xFF84A59D),
  );

  static const obsidian = BoardPalette(
    name: 'Obsidian Steel',
    light: Color(0xFFCFD8E3),
    dark: Color(0xFF334155),
    highlightLight: Color(0xFFFEF08A),
    highlightDark: Color(0xFF64748B),
  );

  static const walnut = BoardPalette(
    name: 'Walnut Studio',
    light: Color(0xFFF0D9B5),
    dark: Color(0xFF9C6B49),
    highlightLight: Color(0xFFF7EC75),
    highlightDark: Color(0xFFC9A649),
  );
}

ThemeData buildSheccTheme() {
  return ThemeData(
    brightness: Brightness.dark,
    scaffoldBackgroundColor: SheccColors.bgMain,
    colorScheme: const ColorScheme.dark(
      primary: SheccColors.accentBlue,
      secondary: SheccColors.accentCyan,
      surface: SheccColors.bgPanel,
      error: SheccColors.dangerRed,
    ),
    appBarTheme: const AppBarTheme(
      backgroundColor: SheccColors.bgPanel,
      foregroundColor: SheccColors.textPrimary,
      elevation: 0,
    ),
    cardTheme: CardThemeData(
      color: SheccColors.bgCard,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(14),
        side: const BorderSide(color: SheccColors.border),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: SheccColors.bgInput,
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: SheccColors.border),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: SheccColors.border),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: SheccColors.accentCyan, width: 1.5),
      ),
      labelStyle: const TextStyle(color: SheccColors.textMuted),
    ),
    elevatedButtonTheme: ElevatedButtonThemeData(
      style: ElevatedButton.styleFrom(
        backgroundColor: SheccColors.accentBlue,
        foregroundColor: Colors.white,
        padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 13),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        textStyle: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
      ),
    ),
    useMaterial3: true,
  );
}

Color reviewLabelColor(String label) {
  switch (label) {
    case 'Brilliant':
      return const Color(0xFF1BBACA);
    case 'Great':
      return const Color(0xFF5C8BB0);
    case 'Best':
      return SheccColors.onlineGreen;
    case 'Excellent':
      return const Color(0xFF68B684);
    case 'Good':
      return const Color(0xFF94A3B8);
    case 'Inaccuracy':
      return const Color(0xFFFACC15);
    case 'Mistake':
      return const Color(0xFFF97316);
    case 'Miss':
      return const Color(0xFFFB7185);
    case 'Blunder':
      return SheccColors.dangerRed;
    default:
      return SheccColors.textMuted;
  }
}

String reviewBadgeGlyph(String label) {
  switch (label) {
    case 'Brilliant':
      return '!!';
    case 'Great':
      return '!';
    case 'Best':
      return '★';
    case 'Inaccuracy':
      return '?!';
    case 'Mistake':
      return '?';
    case 'Miss':
      return '✕';
    case 'Blunder':
      return '??';
    default:
      return '•';
  }
}
