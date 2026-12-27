import 'dart:convert';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

class ApiException implements Exception {
  final int statusCode;
  final String message;
  ApiException(this.statusCode, this.message);

  @override
  String toString() => message;
}

class SheccApiClient {
  static const String appVersion = '3.4.1';
  static const String _kBaseUrlKey = 'shecc_base_url';
  static const String _kTokenKey = 'shecc_jwt_token';
  static const FlutterSecureStorage _secureStorage = FlutterSecureStorage(
    aOptions: AndroidOptions(encryptedSharedPreferences: true),
  );
  void Function(String message, String updateUrl)? onUpdateRequired;

  static const String defaultProductionUrl = 'https://shecc-server.onrender.com';

  String baseUrl;
  String? token;

  SheccApiClient({this.baseUrl = defaultProductionUrl, this.token});

  Future<void> loadSaved() async {
    final prefs = await SharedPreferences.getInstance();
    final saved = prefs.getString(_kBaseUrlKey);
    if (saved != null && saved.isNotEmpty && saved != 'http://10.0.2.2:8000') {
      baseUrl = saved;
    } else {
      baseUrl = defaultProductionUrl;
    }
    String? secureToken;
    try {
      secureToken = await _secureStorage.read(key: _kTokenKey);
    } catch (_) {
      secureToken = null;
    }
    final legacyToken = prefs.getString(_kTokenKey);
    if ((secureToken == null || secureToken.isEmpty) &&
        legacyToken != null &&
        legacyToken.isNotEmpty) {
      token = legacyToken;
      try {
        await _secureStorage.write(key: _kTokenKey, value: legacyToken);
        await prefs.remove(_kTokenKey);
      } catch (_) {}
    } else {
      token = secureToken;
      if (legacyToken != null) {
        await prefs.remove(_kTokenKey);
      }
    }
  }

  Future<void> setBaseUrl(String url) async {
    baseUrl = url.trim().replaceAll(RegExp(r'/+$'), '');
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_kBaseUrlKey, baseUrl);
  }

  Future<void> setToken(String? newToken, {bool persist = true}) async {
    token = newToken;
    try {
      if (newToken == null || !persist) {
        await _secureStorage.delete(key: _kTokenKey);
      } else {
        await _secureStorage.write(key: _kTokenKey, value: newToken);
      }
    } catch (_) {
      // Headless widget/unit tests without platform Keystore channel fall back cleanly.
    }
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_kTokenKey);
  }

  String? resolveUrl(String? relPath) {
    if (relPath == null || relPath.isEmpty) return null;
    if (relPath.startsWith('http://') || relPath.startsWith('https://')) {
      return relPath;
    }
    return '$baseUrl$relPath';
  }

  Map<String, String> _headers({bool auth = true}) {
    final h = <String, String>{
      'Content-Type': 'application/json',
      'X-Shecc-App-Version': appVersion,
    };
    if (auth && token != null) {
      h['Authorization'] = 'Bearer $token';
    }
    return h;
  }

  Map<String, dynamic> _decode(http.Response res) {
    dynamic body;
    if (res.body.isEmpty) {
      body = <String, dynamic>{};
    } else {
      try {
        body = jsonDecode(res.body);
      } on FormatException {
        body = {'detail': res.body.trim()};
      }
    }
    if (res.statusCode >= 200 && res.statusCode < 300) {
      return body is Map<String, dynamic> ? body : {'data': body};
    }
    final msg = (body is Map && body['detail'] != null)
        ? body['detail'].toString()
        : 'HTTP ${res.statusCode}';
    if (res.statusCode == 426 && onUpdateRequired != null) {
      final url = (body is Map && body['update_url'] != null)
          ? body['update_url'].toString()
          : 'https://github.com/hegdepratham/SHECC/releases/latest';
      onUpdateRequired!(msg, url);
    }
    throw ApiException(res.statusCode, msg);
  }

  Future<Map<String, dynamic>> getAppVersion() => _get('/app/version', auth: false);

  Future<Map<String, dynamic>> _get(String path, {bool auth = true}) async {
    final res = await http
        .get(Uri.parse('$baseUrl$path'), headers: _headers(auth: auth))
        .timeout(const Duration(seconds: 35));
    return _decode(res);
  }

  Future<Map<String, dynamic>> _post(String path, Map<String, dynamic> data,
      {bool auth = true}) async {
    final res = await http
        .post(Uri.parse('$baseUrl$path'),
            headers: _headers(auth: auth), body: jsonEncode(data))
        .timeout(const Duration(seconds: 35));
    return _decode(res);
  }

  Future<Map<String, dynamic>> _patch(String path, Map<String, dynamic> data) async {
    final res = await http
        .patch(Uri.parse('$baseUrl$path'),
            headers: _headers(auth: true), body: jsonEncode(data))
        .timeout(const Duration(seconds: 35));
    return _decode(res);
  }

  Future<Map<String, dynamic>> _delete(String path) async {
    final res = await http
        .delete(Uri.parse('$baseUrl$path'), headers: _headers(auth: true))
        .timeout(const Duration(seconds: 35));
    return _decode(res);
  }

  // ---------------- Auth & OTP ----------------
  Future<Map<String, dynamic>> signup({
    required String username,
    required String email,
    required String phone,
    required String password,
  }) =>
      _post(
        '/auth/signup',
        {
          'username': username,
          'email': email,
          'phone': phone,
          'password': password,
        },
        auth: false,
      );

  Future<Map<String, dynamic>> verifyEmail(String email, String code) async {
    final res = await _post('/auth/verify-email', {'email': email, 'code': code},
        auth: false);
    if (res['access_token'] != null) {
      await setToken(res['access_token'].toString());
    }
    return res;
  }

  Future<Map<String, dynamic>> login(
    String identifier,
    String password, {
    bool rememberMe = true,
  }) async {
    final res = await _post(
        '/auth/login', {'identifier': identifier, 'password': password},
        auth: false);
    if (res['access_token'] != null) {
      await setToken(res['access_token'].toString(), persist: rememberMe);
    }
    return res;
  }

  Future<Map<String, dynamic>> refreshSession() async {
    final res = await _post('/auth/refresh', {});
    if (res['access_token'] != null) {
      await setToken(res['access_token'].toString(), persist: true);
    }
    return res;
  }

  Future<Map<String, dynamic>> recoverRequest(String email) =>
      _post('/auth/recover/request', {'email': email}, auth: false);

  Future<Map<String, dynamic>> recoverConfirm(
          String email, String code, String newPassword) =>
      _post(
          '/auth/recover/confirm',
          {'email': email, 'code': code, 'new_password': newPassword},
          auth: false);

  // ---------------- Profile & PFP ----------------
  Future<Map<String, dynamic>> getMe() => _get('/me');
  Future<void> heartbeat() async {
    try {
      await _post('/me/heartbeat', {});
    } catch (_) {}
  }

  Future<String> uploadAvatar(List<int> bytes, String filename) async {
    final req = http.MultipartRequest('POST', Uri.parse('$baseUrl/me/avatar'));
    if (token != null) {
      req.headers['Authorization'] = 'Bearer $token';
    }
    req.files.add(http.MultipartFile.fromBytes('file', bytes, filename: filename));
    final streamed = await req.send().timeout(const Duration(seconds: 20));
    final res = await http.Response.fromStream(streamed);
    final decoded = _decode(res);
    return decoded['avatar_url'].toString();
  }

  // ---------------- Friends, Challenges & Watch ----------------
  Future<Map<String, dynamic>> getFriends() => _get('/friends');
  Future<Map<String, dynamic>> requestFriend(String username) =>
      _post('/friends/request', {'target_username': username});
  Future<Map<String, dynamic>> acceptFriend(String fid) =>
      _post('/friends/$fid/accept', {});
  Future<Map<String, dynamic>> declineFriend(String fid) =>
      _post('/friends/$fid/decline', {});

  Future<Map<String, dynamic>> getUserProfile(String username) =>
      _get('/users/${Uri.encodeComponent(username)}');

  Future<List<dynamic>> getUserGames(String username) async {
    final r = await _get('/users/${Uri.encodeComponent(username)}/games');
    return (r['games'] as List<dynamic>?) ?? [];
  }

  Future<Map<String, dynamic>> getHeadToHead(String username) =>
      _get('/users/${Uri.encodeComponent(username)}/h2h');

  Future<List<dynamic>> getMyOpenings() async {
    final r = await _get('/me/openings');
    return (r['openings'] as List<dynamic>?) ?? [];
  }

  Future<String> getGamePgn(String gameId) async {
    final r = await _get('/games/$gameId/pgn');
    return r['pgn']?.toString() ?? '';
  }

  Future<Map<String, dynamic>> getChallenges() => _get('/challenges');
  Future<Map<String, dynamic>> createChallenge(
          {String? toUsername, String timeControl = '180+0', bool rated = true}) =>
      _post('/challenges', {
        'to_username': toUsername,
        'time_control': timeControl,
        'rated': rated,
      });
  Future<Map<String, dynamic>> acceptChallenge(String cid) =>
      _post('/challenges/$cid/accept', {});
  Future<Map<String, dynamic>> cancelChallenge(String cid) =>
      _post('/challenges/$cid/cancel', {});

  Future<List<dynamic>> getLiveMatches() async {
    final r = await _get('/matches/live');
    return (r['matches'] as List<dynamic>?) ?? [];
  }

  Future<Map<String, dynamic>> getMatchState(String matchId) =>
      _get('/matches/$matchId');

  // ---------------- Bots & Game Review ----------------
  Future<List<dynamic>> getBots() async {
    final r = await _get('/bots', auth: false);
    return (r['bots'] as List<dynamic>?) ?? [];
  }

  Future<Map<String, dynamic>> playBotMove({
    required String fen,
    required String botId,
    required int ply,
  }) =>
      _post('/bots/play-move', {'fen': fen, 'bot_id': botId, 'ply': ply});

  Future<Map<String, dynamic>> finishBotGame({
    required String botId,
    required String humanColor,
    required List<String> movesUci,
    required String result,
    required String termination,
  }) =>
      _post('/bots/finish-game', {
        'bot_id': botId,
        'human_color': humanColor,
        'moves_uci': movesUci,
        'result': result,
        'termination': termination,
      });

  Future<List<dynamic>> getMyGames() async {
    final r = await _get('/me/games');
    return (r['games'] as List<dynamic>?) ?? [];
  }

  Future<Map<String, dynamic>> reviewGame(String gameId) =>
      _post('/games/$gameId/review', {});

  // ---------------- ptm Digital Twin & Training ----------------
  Future<Map<String, dynamic>> getPtmDna() => _get('/ptm/dna', auth: true);

  Future<List<dynamic>> getMistakePuzzles({int limit = 30}) async {
    final r = await _get('/ptm/mistakes?limit=$limit', auth: true);
    return (r['puzzles'] as List<dynamic>?) ?? [];
  }

  Future<List<dynamic>> getMyMistakes({int limit = 30}) async {
    final r = await _get('/me/mistakes?limit=$limit', auth: true);
    return (r['puzzles'] as List<dynamic>?) ?? [];
  }

  Future<Map<String, dynamic>> analyzePosition({
    required String fen,
    int depth = 8,
  }) =>
      _post('/bots/analyze-position', {'fen': fen, 'depth': depth});

  Future<Map<String, dynamic>> sendBotFeedback({
    required String botId,
    required String vote,
    String? fen,
    String? moveUci,
  }) =>
      _post('/bots/feedback', {
        'bot_id': botId,
        'vote': vote,
        'fen': ?fen,
        'move_uci': ?moveUci,
      });

  // ---------------- Admin (ptm only) ----------------
  Future<List<dynamic>> getAdminUsers() async {
    final r = await _get('/admin/users');
    return (r['users'] as List<dynamic>?) ?? [];
  }

  Future<Map<String, dynamic>> createAdminUser({
    required String username,
    required String email,
    required String phone,
    required String password,
    bool emailVerified = true,
    int eloBlitz = 400,
    int eloRapid = 400,
  }) =>
      _post('/admin/users', {
        'username': username,
        'email': email,
        'phone': phone,
        'password': password,
        'email_verified': emailVerified,
        'elo_blitz': eloBlitz,
        'elo_rapid': eloRapid,
      });

  Future<Map<String, dynamic>> updateAdminUser(
    String userId, {
    String? username,
    String? email,
    String? phone,
    String? newPassword,
    bool? emailVerified,
    int? eloBlitz,
    int? eloRapid,
  }) =>
      _patch('/admin/users/$userId', {
        'username': ?username,
        'email': ?email,
        'phone': ?phone,
        if (newPassword != null && newPassword.isNotEmpty) 'new_password': newPassword,
        'email_verified': ?emailVerified,
        'elo_blitz': ?eloBlitz,
        'elo_rapid': ?eloRapid,
      });

  Future<Map<String, dynamic>> deleteAdminUser(String userId) =>
      _delete('/admin/users/$userId');

  // ---------------- WebSockets ----------------
  String _wsBase() {
    if (baseUrl.startsWith('https://')) {
      return baseUrl.replaceFirst('https://', 'wss://');
    }
    return baseUrl.replaceFirst('http://', 'ws://');
  }

  WebSocketChannel connectPresence() {
    final t = Uri.encodeComponent(token ?? '');
    return WebSocketChannel.connect(Uri.parse('${_wsBase()}/ws/presence?token=$t'));
  }

  WebSocketChannel connectMatch(String matchId) {
    final t = Uri.encodeComponent(token ?? '');
    return WebSocketChannel.connect(
        Uri.parse('${_wsBase()}/ws/match/$matchId?token=$t'));
  }
}
