import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../theme.dart';

/// Lightweight local preferences persisted via SharedPreferences.
class SheccPrefs {
  static const String _kBoardKey = 'shecc_board_palette';
  static const String _kHapticsKey = 'shecc_haptics_enabled';

  static final ValueNotifier<String> boardKey = ValueNotifier<String>('midnight');
  static final ValueNotifier<bool> hapticsEnabled = ValueNotifier<bool>(true);

  static BoardPalette get currentPalette {
    switch (boardKey.value) {
      case 'royalWood':
        return BoardPalette.royalWood;
      case 'tournamentBW':
        return BoardPalette.tournamentBW;
      default:
        return BoardPalette.midnight;
    }
  }

  static Future<void> load() async {
    try {
      final p = await SharedPreferences.getInstance();
      boardKey.value = p.getString(_kBoardKey) ?? 'midnight';
      hapticsEnabled.value = p.getBool(_kHapticsKey) ?? true;
    } catch (_) {}
  }

  static Future<void> setBoard(String key) async {
    boardKey.value = key;
    try {
      final p = await SharedPreferences.getInstance();
      await p.setString(_kBoardKey, key);
    } catch (_) {}
  }

  static Future<void> setHaptics(bool enabled) async {
    hapticsEnabled.value = enabled;
    try {
      final p = await SharedPreferences.getInstance();
      await p.setBool(_kHapticsKey, enabled);
    } catch (_) {}
  }
}
