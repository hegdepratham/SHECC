import 'package:flutter/material.dart';

import 'screens/auth_screen.dart';
import 'screens/home_shell.dart';
import 'services/api_client.dart';
import 'theme.dart';

void main() {
  runApp(const SheccApp());
}

class SheccApp extends StatefulWidget {
  const SheccApp({super.key});

  @override
  State<SheccApp> createState() => _SheccAppState();
}

class _SheccAppState extends State<SheccApp> {
  final SheccApiClient _api = SheccApiClient();
  bool _ready = false;

  @override
  void initState() {
    super.initState();
    _init();
  }

  Future<void> _init() async {
    await _api.loadSaved();
    if (_api.token != null) {
      try {
        await _api.getMe();
      } catch (_) {
        await _api.setToken(null);
      }
    }
    if (mounted) setState(() => _ready = true);
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'SHECC',
      debugShowCheckedModeBanner: false,
      theme: buildSheccTheme(),
      home: !_ready
          ? const Scaffold(body: Center(child: CircularProgressIndicator()))
          : (_api.token != null
              ? HomeShell(
                  api: _api,
                  onSignedOut: () => setState(() {}),
                )
              : AuthScreen(
                  api: _api,
                  onAuthenticated: () => setState(() {}),
                )),
    );
  }
}
