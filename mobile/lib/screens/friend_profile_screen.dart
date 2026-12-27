import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../theme.dart';
import '../widgets/chess_avatar.dart';
import '../widgets/error_dialog.dart';
import 'match_screen.dart';

class FriendProfileScreen extends StatefulWidget {
  final SheccApiClient api;
  final Map<String, dynamic> currentUser;
  final String friendUsername;
  final bool oneHandMode;
  final Future<void> Function(String tc)? onChallenge;

  const FriendProfileScreen({
    super.key,
    required this.api,
    required this.currentUser,
    required this.friendUsername,
    this.oneHandMode = false,
    this.onChallenge,
  });

  @override
  State<FriendProfileScreen> createState() => _FriendProfileScreenState();
}

class _FriendProfileScreenState extends State<FriendProfileScreen> {
  Map<String, dynamic>? _profile;
  Map<String, dynamic>? _h2h;
  List<dynamic> _games = [];
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final prof = await widget.api.getUserProfile(widget.friendUsername);
      final games = await widget.api.getUserGames(widget.friendUsername);
      Map<String, dynamic>? h2h;
      try {
        h2h = await widget.api.getHeadToHead(widget.friendUsername);
      } catch (_) {}
      if (!mounted) return;
      setState(() {
        _profile = prof;
        _games = games;
        _h2h = h2h;
      });
    } catch (e) {
      if (mounted) {
        setState(() => _error = e.toString());
        showCopyableError(context, 'Friend Profile Failed', e);
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  String _formatDate(String? iso) {
    if (iso == null || iso.isEmpty) return '—';
    final dt = DateTime.tryParse(iso)?.toLocal();
    if (dt == null) return iso;
    final y = dt.year;
    final m = dt.month.toString().padLeft(2, '0');
    final d = dt.day.toString().padLeft(2, '0');
    return '$y-$m-$d';
  }

  @override
  Widget build(BuildContext context) {
    final p = _profile;
    return Scaffold(
      appBar: AppBar(title: Text(widget.friendUsername)),
      body: RefreshIndicator(
        onRefresh: _load,
        child: _loading && p == null
            ? const Center(child: CircularProgressIndicator())
            : _error != null && p == null
                ? ListView(
                    padding: const EdgeInsets.all(20),
                    children: [
                      Card(
                        child: Padding(
                          padding: const EdgeInsets.all(16),
                          child: Text('Could not load profile: $_error'),
                        ),
                      ),
                    ],
                  )
                : ListView(
                    padding: const EdgeInsets.all(14),
                    children: [
                      Card(
                        child: Padding(
                          padding: const EdgeInsets.all(16),
                          child: Column(
                            children: [
                              Row(
                                children: [
                                  SheccAvatar(
                                    username: p!['username'].toString(),
                                    avatarUrl: widget.api.resolveUrl(p['avatar_url']?.toString()),
                                    radius: 30,
                                    isOnline: p['is_online'] == true,
                                  ),
                                  const SizedBox(width: 14),
                                  Expanded(
                                    child: Column(
                                      crossAxisAlignment: CrossAxisAlignment.start,
                                      children: [
                                        Row(
                                          children: [
                                            Flexible(
                                              child: Text(
                                                p['username'].toString(),
                                                overflow: TextOverflow.ellipsis,
                                                style: const TextStyle(
                                                  fontSize: 20,
                                                  fontWeight: FontWeight.w800,
                                                ),
                                              ),
                                            ),
                                            if (p['role'] == 'admin') ...[
                                              const SizedBox(width: 6),
                                              const Text(
                                                'ADMIN',
                                                style: TextStyle(
                                                  fontSize: 10,
                                                  fontWeight: FontWeight.w800,
                                                  color: SheccColors.accentAmber,
                                                ),
                                              ),
                                            ],
                                          ],
                                        ),
                                        const SizedBox(height: 2),
                                        Text(
                                          '${p['is_online'] == true ? 'Online now' : 'Offline'} · Joined ${_formatDate(p['created_at']?.toString())}',
                                          style: TextStyle(
                                            fontSize: 12,
                                            color: p['is_online'] == true
                                                ? SheccColors.onlineGreen
                                                : SheccColors.textMuted,
                                          ),
                                        ),
                                      ],
                                    ),
                                  ),
                                ],
                              ),
                              const SizedBox(height: 14),
                              Row(
                                children: [
                                  _eloBox('Blitz', p['elo_blitz'] ?? 400, p['perf_elo_blitz'] ?? 400, p['blitz_games'] ?? 0, SheccColors.accentAmber),
                                  const SizedBox(width: 10),
                                  _eloBox('Rapid', p['elo_rapid'] ?? 400, p['perf_elo_rapid'] ?? 400, p['rapid_games'] ?? 0, SheccColors.accentCyan),
                                ],
                              ),
                              if (_h2h != null && ((_h2h!['total'] as num?)?.toInt() ?? 0) > 0) ...[
                                const SizedBox(height: 10),
                                Container(
                                  width: double.infinity,
                                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                                  decoration: BoxDecoration(
                                    color: SheccColors.bgPanel,
                                    borderRadius: BorderRadius.circular(9),
                                    border: Border.all(color: SheccColors.border),
                                  ),
                                  child: Text(
                                    'Head-to-Head: You ${_h2h!['wins']}  ·  Draws ${_h2h!['draws']}  ·  ${p['username']} ${_h2h!['losses']}',
                                    textAlign: TextAlign.center,
                                    style: const TextStyle(
                                      fontSize: 12.5,
                                      fontWeight: FontWeight.w800,
                                      color: SheccColors.accentBlue,
                                    ),
                                  ),
                                ),
                              ],
                              if (widget.onChallenge != null) ...[
                                const SizedBox(height: 12),
                                Row(
                                  children: [
                                    Expanded(
                                      child: ElevatedButton.icon(
                                        onPressed: () => widget.onChallenge!('180+0'),
                                        icon: const Icon(Icons.bolt, size: 17),
                                        label: const Text('Challenge 3m'),
                                      ),
                                    ),
                                    const SizedBox(width: 10),
                                    Expanded(
                                      child: OutlinedButton.icon(
                                        onPressed: () => widget.onChallenge!('600+0'),
                                        icon: const Icon(Icons.timer, size: 17),
                                        label: const Text('Challenge 10m'),
                                      ),
                                    ),
                                  ],
                                ),
                              ],
                            ],
                          ),
                        ),
                      ),
                      const SizedBox(height: 12),
                      Card(
                        child: Padding(
                          padding: const EdgeInsets.all(14),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                'Previous Games (${_games.length})',
                                style: const TextStyle(fontSize: 15.5, fontWeight: FontWeight.w800),
                              ),
                              const SizedBox(height: 6),
                              if (_games.isEmpty)
                                const Padding(
                                  padding: EdgeInsets.symmetric(vertical: 10),
                                  child: Text(
                                    'No games recorded yet.',
                                    style: TextStyle(color: SheccColors.textMuted, fontSize: 12.5),
                                  ),
                                )
                              else
                                ..._games.map((g) {
                                  final w = g['white_username']?.toString() ?? 'White';
                                  final b = g['black_username']?.toString() ?? 'Black';
                                  final res = g['result']?.toString() ?? '*';
                                  final tc = g['time_control']?.toString() ?? g['mode']?.toString() ?? '';
                                  return ListTile(
                                    dense: true,
                                    contentPadding: EdgeInsets.zero,
                                    leading: CircleAvatar(
                                      radius: 17,
                                      backgroundColor: SheccColors.bgPanel,
                                      child: Text(
                                        res == '1/2-1/2' ? '½' : res,
                                        style: const TextStyle(
                                          fontSize: 10.5,
                                          fontWeight: FontWeight.w800,
                                          color: SheccColors.accentBlue,
                                        ),
                                      ),
                                    ),
                                    title: Text(
                                      '$w vs $b',
                                      style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13),
                                    ),
                                    subtitle: Text(
                                      '$tc · ${g['termination']} · ${_formatDate(g['created_at']?.toString())}',
                                      style: const TextStyle(fontSize: 11, color: SheccColors.textMuted),
                                    ),
                                    trailing: const Icon(Icons.chevron_right, color: SheccColors.textMuted),
                                    onTap: () => Navigator.push(
                                      context,
                                      MaterialPageRoute(
                                        builder: (_) => MatchScreen(
                                          api: widget.api,
                                          mode: MatchMode.reviewReplay,
                                          title: '$w vs $b ($res)',
                                          currentUser: widget.currentUser,
                                          reviewGameId: g['id'].toString(),
                                          oneHandMode: widget.oneHandMode,
                                        ),
                                      ),
                                    ),
                                  );
                                }),
                            ],
                          ),
                        ),
                      ),
                    ],
                  ),
      ),
    );
  }

  Widget _eloBox(String label, dynamic elo, dynamic perf, dynamic games, Color col) => Expanded(
        child: Container(
          padding: const EdgeInsets.all(10),
          decoration: BoxDecoration(
            color: SheccColors.bgPanel,
            borderRadius: BorderRadius.circular(10),
            border: Border.all(color: SheccColors.border),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(label, style: const TextStyle(fontSize: 11.5, color: SheccColors.textMuted)),
              const SizedBox(height: 2),
              Text('$elo', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w900, color: col)),
              Text('~$perf skill · $games g', style: const TextStyle(fontSize: 10.5, color: SheccColors.textMuted)),
            ],
          ),
        ),
      );
}
