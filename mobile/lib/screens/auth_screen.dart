import 'package:flutter/material.dart';
import '../services/api_client.dart';
import '../theme.dart';
import 'match_screen.dart';

enum _AuthView { login, signup, verifyOtp, recoverRequest, recoverConfirm }

class AuthScreen extends StatefulWidget {
  final SheccApiClient api;
  final VoidCallback onAuthenticated;

  const AuthScreen({
    super.key,
    required this.api,
    required this.onAuthenticated,
  });

  @override
  State<AuthScreen> createState() => _AuthScreenState();
}

class _AuthScreenState extends State<AuthScreen> {
  _AuthView _view = _AuthView.login;
  bool _busy = false;
  String? _error;
  String? _info;
  String? _devOtpHint;

  final _identCtrl = TextEditingController();
  final _passCtrl = TextEditingController();
  final _userCtrl = TextEditingController();
  final _emailCtrl = TextEditingController();
  final _phoneCtrl = TextEditingController(text: '+91');
  final _otpCtrl = TextEditingController();
  final _newPassCtrl = TextEditingController();

  @override
  void dispose() {
    _identCtrl.dispose();
    _passCtrl.dispose();
    _userCtrl.dispose();
    _emailCtrl.dispose();
    _phoneCtrl.dispose();
    _otpCtrl.dispose();
    _newPassCtrl.dispose();
    super.dispose();
  }

  void _setView(_AuthView v) {
    setState(() {
      _view = v;
      _error = null;
      _info = null;
      _devOtpHint = null;
    });
  }

  Future<void> _showServerConfig() async {
    final ctrl = TextEditingController(text: widget.api.baseUrl);
    final saved = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: SheccColors.bgCard,
        title: const Text('Backend Server URL'),
        content: TextField(
          controller: ctrl,
          decoration: const InputDecoration(
            labelText: 'Server URL',
            hintText: 'http://10.0.2.2:8000 or https://your-app.onrender.com',
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, ctrl.text), child: const Text('Save')),
        ],
      ),
    );
    if (saved != null && saved.trim().isNotEmpty) {
      await widget.api.setBaseUrl(saved);
      if (mounted) {
        setState(() => _info = 'Server set to ${widget.api.baseUrl}');
      }
    }
  }

  Future<void> _doLogin() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.api.login(_identCtrl.text.trim(), _passCtrl.text);
      widget.onAuthenticated();
    } catch (e) {
      setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _doSignup() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final res = await widget.api.signup(
        username: _userCtrl.text.trim(),
        email: _emailCtrl.text.trim(),
        phone: _phoneCtrl.text.trim(),
        password: _passCtrl.text,
      );
      setState(() {
        _view = _AuthView.verifyOtp;
        _info = res['message']?.toString();
        _devOtpHint = res['dev_otp_preview']?.toString();
      });
    } catch (e) {
      setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _doVerifyOtp() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.api.verifyEmail(_emailCtrl.text.trim(), _otpCtrl.text.trim());
      widget.onAuthenticated();
    } catch (e) {
      setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _doRecoverRequest() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final res = await widget.api.recoverRequest(_emailCtrl.text.trim());
      setState(() {
        _view = _AuthView.recoverConfirm;
        _info = res['message']?.toString();
        _devOtpHint = res['dev_otp_preview']?.toString();
      });
    } catch (e) {
      setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _doRecoverConfirm() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.api.recoverConfirm(
        _emailCtrl.text.trim(),
        _otpCtrl.text.trim(),
        _newPassCtrl.text,
      );
      setState(() {
        _view = _AuthView.login;
        _info = 'Password updated! Sign in now.';
        _devOtpHint = null;
      });
    } catch (e) {
      setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(22),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 420),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      ClipRRect(
                        borderRadius: BorderRadius.circular(12),
                        child: Container(
                          color: SheccColors.bgCard,
                          padding: const EdgeInsets.all(8),
                          child: Image.asset('assets/pieces/wN.png', width: 42, height: 42),
                        ),
                      ),
                      const SizedBox(width: 12),
                      const Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text('SHECC',
                                style: TextStyle(
                                    fontSize: 26,
                                    fontWeight: FontWeight.w900,
                                    color: SheccColors.accentCyan)),
                            Text('Chess Twin · 1v1 · Live Watch',
                                style: TextStyle(color: SheccColors.textMuted, fontSize: 12)),
                          ],
                        ),
                      ),
                      IconButton(
                        onPressed: _showServerConfig,
                        icon: const Icon(Icons.dns_rounded, color: SheccColors.textMuted),
                        tooltip: 'Server URL',
                      ),
                    ],
                  ),
                  const SizedBox(height: 20),
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(18),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Text(
                            _titleFor(_view),
                            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
                          ),
                          const SizedBox(height: 14),
                          if (_error != null) _banner(_error!, SheccColors.dangerRed),
                          if (_info != null) _banner(_info!, SheccColors.onlineGreen),
                          if (_devOtpHint != null)
                            _banner('Dev OTP Code: $_devOtpHint', SheccColors.accentAmber),
                          ..._buildFields(),
                          const SizedBox(height: 14),
                          ElevatedButton(
                            onPressed: _busy ? null : _submitAction,
                            child: _busy
                                ? const SizedBox(
                                    height: 18,
                                    width: 18,
                                    child: CircularProgressIndicator(strokeWidth: 2),
                                  )
                                : Text(_buttonLabel()),
                          ),
                          const SizedBox(height: 10),
                          ..._buildSwitchLinks(),
                        ],
                      ),
                    ),
                  ),
                  const SizedBox(height: 14),
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(14),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          const Text('Offline Playground (No Server Required)',
                              style: TextStyle(fontSize: 13, fontWeight: FontWeight.w800, color: SheccColors.textMuted)),
                          const SizedBox(height: 10),
                          Wrap(
                            spacing: 8,
                            runSpacing: 8,
                            alignment: WrapAlignment.spaceEvenly,
                            children: [
                              OutlinedButton.icon(
                                onPressed: () => _openOffline(MatchMode.offline1v1, 'Offline 1v1 (Pass & Play)'),
                                icon: const Icon(Icons.people_outline, size: 17, color: SheccColors.onlineGreen),
                                label: const Text('Offline 1v1'),
                              ),
                              OutlinedButton.icon(
                                onPressed: () => _openOffline(MatchMode.analysis, 'Analysis Board'),
                                icon: const Icon(Icons.analytics_outlined, size: 17, color: SheccColors.accentCyan),
                                label: const Text('Analysis'),
                              ),
                              OutlinedButton.icon(
                                onPressed: () => _openOffline(MatchMode.boardEditor, 'Board Editor'),
                                icon: const Icon(Icons.dashboard_customize_outlined, size: 17, color: SheccColors.accentAmber),
                                label: const Text('Editor'),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  void _openOffline(MatchMode mode, String title) {
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => MatchScreen(
          api: widget.api,
          mode: mode,
          title: title,
          currentUser: const {'id': 'offline', 'username': 'offline'},
        ),
      ),
    );
  }

  Widget _banner(String text, Color color) => Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          color: color.withValues(alpha: 0.14),
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: color.withValues(alpha: 0.5)),
        ),
        child: Text(text, style: TextStyle(color: color, fontSize: 12, fontWeight: FontWeight.w600)),
      );

  String _titleFor(_AuthView v) {
    switch (v) {
      case _AuthView.login:
        return 'Sign In';
      case _AuthView.signup:
        return 'Create Account';
      case _AuthView.verifyOtp:
        return 'Verify Email OTP';
      case _AuthView.recoverRequest:
        return 'Recover Account';
      case _AuthView.recoverConfirm:
        return 'Set New Password';
    }
  }

  String _buttonLabel() {
    switch (_view) {
      case _AuthView.login:
        return 'Sign In';
      case _AuthView.signup:
        return 'Create & Send OTP';
      case _AuthView.verifyOtp:
        return 'Verify & Activate';
      case _AuthView.recoverRequest:
        return 'Send Recovery OTP';
      case _AuthView.recoverConfirm:
        return 'Reset Password';
    }
  }

  void _submitAction() {
    switch (_view) {
      case _AuthView.login:
        _doLogin();
      case _AuthView.signup:
        _doSignup();
      case _AuthView.verifyOtp:
        _doVerifyOtp();
      case _AuthView.recoverRequest:
        _doRecoverRequest();
      case _AuthView.recoverConfirm:
        _doRecoverConfirm();
    }
  }

  List<Widget> _buildFields() {
    switch (_view) {
      case _AuthView.login:
        return [
          TextField(
            controller: _identCtrl,
            decoration: const InputDecoration(
              labelText: 'Username or Email',
              prefixIcon: Icon(Icons.person_outline),
            ),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: _passCtrl,
            obscureText: true,
            decoration: const InputDecoration(
              labelText: 'Password',
              prefixIcon: Icon(Icons.lock_outline),
            ),
          ),
        ];
      case _AuthView.signup:
        return [
          TextField(
            controller: _userCtrl,
            decoration: const InputDecoration(
              labelText: 'Username (min 5 chars)',
              prefixIcon: Icon(Icons.alternate_email),
            ),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: _emailCtrl,
            keyboardType: TextInputType.emailAddress,
            decoration: const InputDecoration(
              labelText: 'Email (required)',
              prefixIcon: Icon(Icons.email_outlined),
            ),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: _phoneCtrl,
            keyboardType: TextInputType.phone,
            decoration: const InputDecoration(
              labelText: 'Phone (+country code, required)',
              prefixIcon: Icon(Icons.phone_outlined),
            ),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: _passCtrl,
            obscureText: true,
            decoration: const InputDecoration(
              labelText: 'Password (min 8 chars)',
              prefixIcon: Icon(Icons.lock_outline),
            ),
          ),
        ];
      case _AuthView.verifyOtp:
        return [
          TextField(
            controller: _emailCtrl,
            decoration: const InputDecoration(labelText: 'Email', prefixIcon: Icon(Icons.email_outlined)),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: _otpCtrl,
            keyboardType: TextInputType.number,
            decoration: const InputDecoration(
              labelText: '6-Digit Email OTP',
              prefixIcon: Icon(Icons.pin_outlined),
            ),
          ),
        ];
      case _AuthView.recoverRequest:
        return [
          TextField(
            controller: _emailCtrl,
            keyboardType: TextInputType.emailAddress,
            decoration: const InputDecoration(
              labelText: 'Registered Email',
              prefixIcon: Icon(Icons.email_outlined),
            ),
          ),
        ];
      case _AuthView.recoverConfirm:
        return [
          TextField(
            controller: _otpCtrl,
            keyboardType: TextInputType.number,
            decoration: const InputDecoration(labelText: '6-Digit Email OTP', prefixIcon: Icon(Icons.pin_outlined)),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: _newPassCtrl,
            obscureText: true,
            decoration: const InputDecoration(labelText: 'New Password (min 8 chars)', prefixIcon: Icon(Icons.lock_reset)),
          ),
        ];
    }
  }

  List<Widget> _buildSwitchLinks() {
    if (_view == _AuthView.login) {
      return [
        Wrap(
          alignment: WrapAlignment.spaceBetween,
          spacing: 8,
          children: [
            TextButton(onPressed: () => _setView(_AuthView.signup), child: const Text('Create Account')),
            TextButton(onPressed: () => _setView(_AuthView.recoverRequest), child: const Text('Forgot Password?')),
          ],
        ),
      ];
    }
    return [
      TextButton(onPressed: () => _setView(_AuthView.login), child: const Text('Back to Sign In')),
    ];
  }
}
