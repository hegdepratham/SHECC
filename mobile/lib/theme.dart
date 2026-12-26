import 'package:flutter/material.dart';

/// Royal Indian Chess (Chaturanga / Mysore Palace) palette —
/// rosewood, sandalwood-ebony, antique gold, ivory parchment, peacock emerald,
/// saffron marigold, and sindoor crimson. Zero neon glow.
class SheccColors {
  static const Color bgMain = Color(0xFF161210); // Deep sandalwood ebony
  static const Color bgPanel = Color(0xFF211A16); // Polished rosewood
  static const Color bgCard = Color(0xFF2B211C); // Aged teak / royal maroon-brown
  static const Color bgInput = Color(0xFF110E0C); // Dark ebony
  static const Color border = Color(0xFF4A3828); // Carved brass-wood hairline
  static const Color textPrimary = Color(0xFFF5ECD7); // Mysore ivory parchment
  static const Color textMuted = Color(0xFFB3A089); // Warm sandstone
  static const Color accentBlue = Color(0xFFD4AF37); // Royal antique gold (primary)
  static const Color accentCyan = Color(0xFFE8CE97); // Warm champagne / ivory-gold
  static const Color accentAmber = Color(0xFFDF8B2E); // Saffron marigold
  static const Color onlineGreen = Color(0xFF4E8A63); // Royal emerald / peacock sage
  static const Color dangerRed = Color(0xFFB9413A); // Sindoor / kumkum crimson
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

  /// Optional Royal Rosewood & Ivory board palette.
  static const royalWood = BoardPalette(
    name: 'Royal Rosewood',
    light: Color(0xFFF0DEC0),
    dark: Color(0xFF7B4A31),
    highlightLight: Color(0xFFE8C964),
    highlightDark: Color(0xFFB08A32),
  );

  static const tournamentBW = BoardPalette(
    name: 'Tournament B&W',
    light: Color(0xFFEFEDE8),
    dark: Color(0xFF5A5652),
    highlightLight: Color(0xFFE3D487),
    highlightDark: Color(0xFF9C8A46),
  );

  static const walnut = royalWood;
}

ThemeData buildSheccTheme() {
  return ThemeData(
    brightness: Brightness.dark,
    scaffoldBackgroundColor: SheccColors.bgMain,
    splashFactory: InkSparkle.splashFactory,
    colorScheme: const ColorScheme.dark(
      primary: SheccColors.accentBlue,
      onPrimary: Color(0xFF16110D),
      secondary: SheccColors.accentCyan,
      onSecondary: Color(0xFF16110D),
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
        letterSpacing: 0.3,
      ),
    ),
    cardTheme: CardThemeData(
      color: SheccColors.bgCard,
      elevation: 0,
      margin: const EdgeInsets.symmetric(vertical: 4),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(10),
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
        borderRadius: BorderRadius.circular(9),
        borderSide: const BorderSide(color: SheccColors.border),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(9),
        borderSide: const BorderSide(color: SheccColors.border),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(9),
        borderSide: const BorderSide(color: SheccColors.accentBlue, width: 1.5),
      ),
      labelStyle: const TextStyle(color: SheccColors.textMuted),
      hintStyle: const TextStyle(color: SheccColors.textMuted),
    ),
    elevatedButtonTheme: ElevatedButtonThemeData(
      style: ElevatedButton.styleFrom(
        backgroundColor: SheccColors.accentBlue,
        foregroundColor: const Color(0xFF16110D),
        elevation: 0,
        padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 12),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(9)),
        textStyle: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13.5, letterSpacing: 0.2),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: SheccColors.textPrimary,
        side: const BorderSide(color: SheccColors.border),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 11),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(9)),
        textStyle: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13),
      ),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: SheccColors.bgPanel,
      indicatorColor: SheccColors.accentBlue.withValues(alpha: 0.20),
      height: 64,
      labelTextStyle: WidgetStateProperty.resolveWith((states) {
        final selected = states.contains(WidgetState.selected);
        return TextStyle(
          fontSize: 11.5,
          fontWeight: selected ? FontWeight.w800 : FontWeight.w500,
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
        borderRadius: BorderRadius.circular(9),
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
      return const Color(0xFF2FA3A0); // Peacock teal
    case 'Great':
      return const Color(0xFF5D87AD); // Jaipur indigo
    case 'Best':
      return SheccColors.onlineGreen;
    case 'Excellent':
      return const Color(0xFF7DA372);
    case 'Good':
      return SheccColors.textMuted;
    case 'Inaccuracy':
      return const Color(0xFFD6B554); // Brass yellow
    case 'Mistake':
      return SheccColors.accentAmber;
    case 'Miss':
      return const Color(0xFFCC6459);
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
