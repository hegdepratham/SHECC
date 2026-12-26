import 'package:flutter/material.dart';

/// Classic wooden & ivory chessboard palette — warm, understated, and tactile.
class SheccColors {
  static const Color bgMain = Color(0xFF1A1613); // Espresso walnut
  static const Color bgPanel = Color(0xFF241E19); // Smoked oak
  static const Color bgCard = Color(0xFF2E2620); // Warm walnut card
  static const Color bgInput = Color(0xFF14110E); // Dark roasted oak
  static const Color border = Color(0xFF453A31); // Woodgrain hairline
  static const Color textPrimary = Color(0xFFF3EBD9); // Chess-square ivory
  static const Color textMuted = Color(0xFFAD9F90); // Warm stone
  static const Color accentBlue = Color(0xFFC8A26A); // Burnished maple gold (primary)
  static const Color accentCyan = Color(0xFFE6D2AE); // Pale parchment gold (secondary)
  static const Color accentAmber = Color(0xFFD99B4E); // Aged amber (blitz/admin/hints)
  static const Color onlineGreen = Color(0xFF7FA06B); // Tournament felt sage
  static const Color dangerRed = Color(0xFFC85A4A); // Muted brick red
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

  /// Original in-game chessboard palette (kept unchanged).
  static const midnight = BoardPalette(
    name: 'Midnight',
    light: Color(0xFFDCE4EF),
    dark: Color(0xFF4D6480),
    highlightLight: Color(0xFFFDE68A),
    highlightDark: Color(0xFF84A59D),
  );

  /// Classic wooden chessboard option (Maple Ivory & Walnut).
  static const classicWood = BoardPalette(
    name: 'Classic Wood',
    light: Color(0xFFF0D9B5),
    dark: Color(0xFF8C623E),
    highlightLight: Color(0xFFE6D373),
    highlightDark: Color(0xFFB5943B),
  );

  /// Classic tournament Black & White (Alabaster & Charcoal).
  static const tournamentBW = BoardPalette(
    name: 'Tournament B&W',
    light: Color(0xFFEFEDE8),
    dark: Color(0xFF5A5652),
    highlightLight: Color(0xFFE3D487),
    highlightDark: Color(0xFF9C8A46),
  );

  static const walnut = classicWood;
}

ThemeData buildSheccTheme() {
  return ThemeData(
    brightness: Brightness.dark,
    scaffoldBackgroundColor: SheccColors.bgMain,
    splashFactory: InkSparkle.splashFactory,
    colorScheme: const ColorScheme.dark(
      primary: SheccColors.accentBlue,
      onPrimary: Color(0xFF1A140F),
      secondary: SheccColors.accentCyan,
      onSecondary: Color(0xFF1A140F),
      surface: SheccColors.bgPanel,
      onSurface: SheccColors.textPrimary,
      error: SheccColors.dangerRed,
    ),
    pageTransitionsTheme: const PageTransitionsTheme(
      builders: {
        TargetPlatform.android: FadeUpwardsPageTransitionsBuilder(),
        TargetPlatform.iOS: FadeUpwardsPageTransitionsBuilder(),
      },
    ),
    appBarTheme: const AppBarTheme(
      backgroundColor: SheccColors.bgPanel,
      foregroundColor: SheccColors.textPrimary,
      elevation: 0,
      scrolledUnderElevation: 0,
      centerTitle: false,
      titleTextStyle: TextStyle(
        color: SheccColors.textPrimary,
        fontSize: 17,
        fontWeight: FontWeight.w700,
        letterSpacing: 0.2,
      ),
    ),
    cardTheme: CardThemeData(
      color: SheccColors.bgCard,
      elevation: 0,
      margin: const EdgeInsets.symmetric(vertical: 4),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(11),
        side: const BorderSide(color: SheccColors.border, width: 1),
      ),
    ),
    dividerTheme: const DividerThemeData(
      color: SheccColors.border,
      thickness: 1,
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: SheccColors.bgInput,
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: SheccColors.border),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: SheccColors.border),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: SheccColors.accentBlue, width: 1.5),
      ),
      labelStyle: const TextStyle(color: SheccColors.textMuted),
      hintStyle: const TextStyle(color: SheccColors.textMuted),
    ),
    elevatedButtonTheme: ElevatedButtonThemeData(
      style: ElevatedButton.styleFrom(
        backgroundColor: SheccColors.accentBlue,
        foregroundColor: const Color(0xFF1A140F),
        elevation: 0,
        padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 12),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
        textStyle: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13.5, letterSpacing: 0.15),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: SheccColors.textPrimary,
        side: const BorderSide(color: SheccColors.border),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 11),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
        textStyle: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13),
      ),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: SheccColors.bgPanel,
      indicatorColor: SheccColors.accentBlue.withValues(alpha: 0.22),
      height: 64,
      labelTextStyle: WidgetStateProperty.resolveWith((states) {
        final selected = states.contains(WidgetState.selected);
        return TextStyle(
          fontSize: 11.5,
          fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
          color: selected ? SheccColors.accentBlue : SheccColors.textMuted,
        );
      }),
      iconTheme: WidgetStateProperty.resolveWith((states) {
        final selected = states.contains(WidgetState.selected);
        return IconThemeData(
          size: 22,
          color: selected ? SheccColors.accentBlue : SheccColors.textMuted,
        );
      }),
    ),
    chipTheme: ChipThemeData(
      backgroundColor: SheccColors.bgPanel,
      selectedColor: SheccColors.accentBlue.withValues(alpha: 0.28),
      side: const BorderSide(color: SheccColors.border),
      labelStyle: const TextStyle(color: SheccColors.textPrimary, fontSize: 12),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
    ),
    snackBarTheme: SnackBarThemeData(
      backgroundColor: SheccColors.bgCard,
      contentTextStyle: const TextStyle(color: SheccColors.textPrimary),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(10),
        side: const BorderSide(color: SheccColors.border),
      ),
      behavior: SnackBarBehavior.floating,
    ),
    useMaterial3: true,
  );
}

Color reviewLabelColor(String label) {
  switch (label) {
    case 'Brilliant':
      return const Color(0xFF39A9A6);
    case 'Great':
      return const Color(0xFF6B93B3);
    case 'Best':
      return SheccColors.onlineGreen;
    case 'Excellent':
      return const Color(0xFF8AA878);
    case 'Good':
      return SheccColors.textMuted;
    case 'Inaccuracy':
      return const Color(0xFFD6B554);
    case 'Mistake':
      return const Color(0xFFD4884B);
    case 'Miss':
      return const Color(0xFFCC6C65);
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
