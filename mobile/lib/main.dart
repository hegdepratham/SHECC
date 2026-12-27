import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'screens/home_shell.dart';
import 'services/api_client.dart';
import 'services/shecc_prefs.dart';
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
  bool _updateRequired = false;
  String _updateMessage = 'This version of Shecc is no longer supported. Please update to continue.';
  String _updateUrl = 'https://github.com/hegdepratham/SHECC/releases/latest';

  @override
  void initState() {
    super.initState();
    _api.onUpdateRequired = (msg, url) {
      if (!mounted) return;
      setState(() {
        _updateRequired = true;
        _updateMessage = msg;
        _updateUrl = url;
      });
    };
    _init();
  }

  int _compareSemver(String a, String b) {
    List<int> parse(String s) => s
        .trim()
        .replaceFirst(RegExp(r'^[vV]'), '')
        .split('.')
        .map((p) => int.tryParse(p) ?? 0)
        .toList();
    final pa = parse(a);
    final pb = parse(b);
    for (var i = 0; i < 3; i++) {
      final va = i < pa.length ? pa[i] : 0;
      final vb = i < pb.length ? pb[i] : 0;
      if (va != vb) return va.compareTo(vb);
    }
    return 0;
  }

  Future<void> _init() async {
    await SheccPrefs.load();
    try {
      final ver = await _api.getAppVersion();
      final minVer = ver['min_version']?.toString() ?? '0.0.0';
      if (_compareSemver(SheccApiClient.appVersion, minVer) < 0) {
        if (mounted) {
          setState(() {
            _updateRequired = true;
            _updateMessage =
                'Shecc v${SheccApiClient.appVersion} is discontinued. Update to v${ver['latest_version'] ?? minVer} to keep using online services.';
            _updateUrl = ver['update_url']?.toString() ?? _updateUrl;
            _ready = true;
          });
        }
        return;
      }
    } catch (_) {
      // Offline launch: allow offline modes cleanly.
    }

    await _api.loadSaved();
    if (_api.token != null) {
      try {
        await _api.refreshSession();
      } on ApiException catch (e) {
        if (e.statusCode == 401) {
          await _api.setToken(null);
        }
      } catch (_) {
        // Transient/offline network error: preserve saved session.
      }
    }
    if (mounted) setState(() => _ready = true);
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Shecc',
      debugShowCheckedModeBanner: false,
      theme: buildSheccTheme(),
      home: !_ready
          ? const Scaffold(body: Center(child: CircularProgressIndicator()))
          : (_updateRequired
              ? _ForceUpdateScreen(message: _updateMessage, updateUrl: _updateUrl)
              : HomeShell(
                  api: _api,
                  onSignedOut: () => setState(() {}),
                )),
    );
  }
}

class _ForceUpdateScreen extends StatelessWidget {
  final String message;
  final String updateUrl;

  const _ForceUpdateScreen({required this.message, required this.updateUrl});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Card(
              child: Padding(
                padding: const EdgeInsets.all(22),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const Icon(Icons.system_update_rounded, size: 52, color: SheccColors.accentAmber),
                    const SizedBox(height: 12),
                    const Text(
                      'Update Required',
                      style: TextStyle(fontSize: 21, fontWeight: FontWeight.w800),
                    ),
                    const SizedBox(height: 8),
                    Text(
                      message,
                      textAlign: TextAlign.center,
                      style: const TextStyle(fontSize: 13, color: SheccColors.textMuted),
                    ),
                    const SizedBox(height: 14),
                    SelectableText(
                      updateUrl,
                      textAlign: TextAlign.center,
                      style: const TextStyle(
                        fontSize: 12,
                        color: SheccColors.accentCyan,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                    const SizedBox(height: 16),
                    ElevatedButton.icon(
                      onPressed: () {
                        Clipboard.setData(ClipboardData(text: updateUrl));
                        ScaffoldMessenger.of(context).showSnackBar(
                          const SnackBar(content: Text('Download link copied — open in browser to update.')),
                        );
                      },
                      icon: const Icon(Icons.copy_rounded, size: 17),
                      label: const Text('Copy Update Link'),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
