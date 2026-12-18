import 'dart:async';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../services/api_client.dart';
import '../theme.dart';
import '../widgets/chess_avatar.dart';
import 'match_screen.dart';
import 'profile_screen.dart';

class HomeShell extends StatefulWidget {
  final SheccApiClient api;
  final VoidCallback onSignedOut;

  const HomeShell({super.key, required this.api, required this.onSignedOut});

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int _tabIndex = 0; // 0 = Challenge, 1 = Playground
  Map<String, dynamic>? _me;
  List<dynamic> _friends = [];
  List<dynamic> _incomingChallenges = [];
  List<dynamic> _openChallenges = [];
  List<dynamic> _liveMatches = [];
  List<dynamic> _bots = [];
  Map<String, dynamic>? _ptmDna;
  String _botColor = 'white';

  WebSocketChannel? _presenceWs;
  StreamSubscription? _presenceSub;
  Timer? _pollTimer;

  @override
  void initState() {
    super.initState();
    _loadAll();
    _connectPresence();
    _pollTimer = Timer.periodic(const Duration(seconds: 12), (_) {
      widget.api.heartbeat();
      _refreshChallengeData();
    });
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    _presenceSub?.cancel();
    _presenceWs?.sink.close();
    super.dispose();
  }

  void _connectPresence() {
    try {
      _presenceWs = widget.api.connectPresence();
      _presenceSub = _presenceWs!.stream.listen((raw) {
        final msg = jsonDecode(raw.toString());
        if (msg is! Map<String, dynamic>) return;
        if (msg['type'] == 'challenge_accepted' && msg['match_id'] != null && mounted && _me != null) {
          Navigator.push(
            context,
            MaterialPageRoute(
              builder: (_) => MatchScreen(
                api: widget.api,
                mode: MatchMode.online1v1,
                title: '1v1 vs ${msg['opponent']} (${msg['time_control']})',
                currentUser: _me!,
                matchId: msg['match_id'].toString(),
              ),
            ),
          );
        } else if (msg['type'] == 'challenge_received' || msg['type'] == 'friend_request') {
          _refreshChallengeData();
        }
      });
    } catch (_) {}
  }

  Future<void> _loadAll() async {
    try {
      final me = await widget.api.getMe();
      final bots = await widget.api.getBots();
      if (!mounted) return;
      setState(() {
        _me = me;
        _bots = bots;
      });
      await _refreshChallengeData();
      try {
        final dna = await widget.api.getPtmDna();
        if (mounted) setState(() => _ptmDna = dna);
      } catch (_) {}
    } catch (_) {
      widget.onSignedOut();
    }
  }

  Future<void> _refreshChallengeData() async {
    try {
      final fr = await widget.api.getFriends();
      final ch = await widget.api.getChallenges();
      final live = await widget.api.getLiveMatches();
      final me = await widget.api.getMe();
      if (!mounted) return;
      setState(() {
        _me = me;
        _friends = (fr['friends'] as List<dynamic>?) ?? [];
        _incomingChallenges = (ch['incoming'] as List<dynamic>?) ?? [];
        _openChallenges = (ch['open_lobby'] as List<dynamic>?) ?? [];
        _liveMatches = live;
      });
    } catch (_) {}
  }

  Future<void> _sendChallenge({String? toUser, required String tc}) async {
    try {
      await widget.api.createChallenge(toUsername: toUser, timeControl: tc, rated: true);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(toUser != null ? 'Challenged $toUser ($tc)' : 'Open $tc challenge posted')),
        );
      }
      await _refreshChallengeData();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString())));
      }
    }
  }

  Future<void> _acceptChallenge(String cid, String vsName, String tc) async {
    try {
      final res = await widget.api.acceptChallenge(cid);
      final mid = res['match_id']?.toString();
      if (mid != null && mounted && _me != null) {
        Navigator.push(
          context,
          MaterialPageRoute(
            builder: (_) => MatchScreen(
              api: widget.api,
              mode: MatchMode.online1v1,
              title: '1v1 vs $vsName ($tc)',
              currentUser: _me!,
              matchId: mid,
            ),
          ),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString())));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final user = _me;
    if (user == null) {
      return const Scaffold(body: Center(child: CircularProgressIndicator()));
    }
    final uname = user['username'].toString();
    final role = user['role'].toString().toUpperCase();
    final blitz = user['elo_blitz'] ?? 400;
    final rapid = user['elo_rapid'] ?? 400;
    final avUrl = widget.api.resolveUrl(user['avatar_url']?.toString());

    return Scaffold(
      body: SafeArea(
        child: Column(
          children: [
            // Persistent Top Bar: PFP + Profile + Elo (Tap -> Profile Screen)
            InkWell(
              onTap: () {
                Navigator.push(
                  context,
                  MaterialPageRoute(
                    builder: (_) => ProfileScreen(
                      api: widget.api,
                      initialUser: user,
                      onProfileChanged: _loadAll,
                      onSignedOut: widget.onSignedOut,
                    ),
                  ),
                );
              },
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                decoration: const BoxDecoration(
                  color: SheccColors.bgPanel,
                  border: Border(bottom: BorderSide(color: SheccColors.border)),
                ),
                child: Row(
                  children: [
                    SheccAvatar(username: uname, avatarUrl: avUrl, radius: 20, isOnline: true),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Text(uname, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15)),
                              const SizedBox(width: 6),
                              Text(role,
                                  style: TextStyle(
                                    fontSize: 9.5,
                                    fontWeight: FontWeight.w800,
                                    color: role == 'ADMIN' ? SheccColors.accentAmber : SheccColors.accentCyan,
                                  )),
                            ],
                          ),
                          const Text('Tap for Profile · Friends · History',
                              style: TextStyle(fontSize: 10.5, color: SheccColors.textMuted)),
                        ],
                      ),
                    ),
                    _eloPill('⚡ $blitz', SheccColors.accentAmber),
                    const SizedBox(width: 6),
                    _eloPill('⏱ $rapid', SheccColors.accentCyan),
                  ],
                ),
              ),
            ),
            Expanded(
              child: _tabIndex == 0 ? _buildChallengeTab() : _buildPlaygroundTab(),
            ),
          ],
        ),
      ),
      bottomNavigationBar: NavigationBar(
        backgroundColor: SheccColors.bgPanel,
        indicatorColor: SheccColors.accentBlue.withValues(alpha: 0.25),
        selectedIndex: _tabIndex,
        onDestinationSelected: (i) => setState(() => _tabIndex = i),
        destinations: const [
          NavigationDestination(
            icon: Icon(Icons.flash_on_outlined),
            selectedIcon: Icon(Icons.flash_on, color: SheccColors.accentCyan),
            label: 'Challenge',
          ),
          NavigationDestination(
            icon: Icon(Icons.grid_view_outlined),
            selectedIcon: Icon(Icons.grid_view_rounded, color: SheccColors.accentCyan),
            label: 'Playground',
          ),
        ],
      ),
    );
  }

  Widget _eloPill(String label, Color col) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
        decoration: BoxDecoration(
          color: col.withValues(alpha: 0.16),
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: col.withValues(alpha: 0.45)),
        ),
        child: Text(label, style: TextStyle(fontWeight: FontWeight.w800, fontSize: 11.5, color: col)),
      );

  Widget _buildChallengeTab() {
    return RefreshIndicator(
      onRefresh: _refreshChallengeData,
      child: ListView(
        padding: const EdgeInsets.all(14),
        children: [
          Row(
            children: [
              Expanded(
                child: ElevatedButton.icon(
                  onPressed: () => _sendChallenge(tc: '180+0'),
                  icon: const Icon(Icons.bolt, color: SheccColors.accentAmber),
                  label: const Text('3 min Blitz'),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: ElevatedButton.icon(
                  onPressed: () => _sendChallenge(tc: '600+0'),
                  icon: const Icon(Icons.timer, color: SheccColors.accentCyan),
                  label: const Text('10 min Rapid'),
                ),
              ),
            ],
          ),
          if (_incomingChallenges.isNotEmpty) ...[
            const SizedBox(height: 14),
            const Text('Incoming Challenges', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 14)),
            const SizedBox(height: 6),
            ..._incomingChallenges.map((c) => Card(
                  child: ListTile(
                    leading: SheccAvatar(
                      username: c['from_username'].toString(),
                      avatarUrl: widget.api.resolveUrl(c['from_avatar']?.toString()),
                      radius: 18,
                      isOnline: true,
                    ),
                    title: Text('${c['from_username']} (${c['from_elo']})'),
                    subtitle: Text(c['time_control'] == '180+0' ? '⚡ 3 min Blitz' : '⏱ 10 min Rapid'),
                    trailing: ElevatedButton(
                      onPressed: () => _acceptChallenge(
                        c['challenge_id'].toString(),
                        c['from_username'].toString(),
                        c['time_control'].toString(),
                      ),
                      child: const Text('Play'),
                    ),
                  ),
                )),
          ],
          const SizedBox(height: 14),
          const Text('Online Friends', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 14)),
          const SizedBox(height: 6),
          if (_friends.isEmpty)
            const Card(
              child: Padding(
                padding: EdgeInsets.all(14),
                child: Text('Tap your Profile at the top to add friends.',
                    style: TextStyle(color: SheccColors.textMuted, fontSize: 12.5)),
              ),
            ),
          ..._friends.map((f) => Card(
                child: ListTile(
                  leading: SheccAvatar(
                    username: f['username'].toString(),
                    avatarUrl: widget.api.resolveUrl(f['avatar_url']?.toString()),
                    radius: 18,
                    isOnline: f['is_online'] == true,
                  ),
                  title: Text(f['username'].toString(), style: const TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text('⚡ ${f['elo_blitz']}  ·  ⏱ ${f['elo_rapid']}',
                      style: const TextStyle(fontSize: 11.5, color: SheccColors.textMuted)),
                  trailing: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      IconButton(
                        tooltip: 'Challenge 3m',
                        icon: const Icon(Icons.bolt, color: SheccColors.accentAmber),
                        onPressed: () => _sendChallenge(toUser: f['username'].toString(), tc: '180+0'),
                      ),
                      IconButton(
                        tooltip: 'Challenge 10m',
                        icon: const Icon(Icons.timer, color: SheccColors.accentCyan),
                        onPressed: () => _sendChallenge(toUser: f['username'].toString(), tc: '600+0'),
                      ),
                    ],
                  ),
                ),
              )),
          if (_openChallenges.isNotEmpty) ...[
            const SizedBox(height: 14),
            const Text('Open Lobby', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 14)),
            const SizedBox(height: 6),
            ..._openChallenges.map((c) => Card(
                  child: ListTile(
                    title: Text('${c['from_username']} (${c['from_elo']})'),
                    subtitle: Text(c['time_control'] == '180+0' ? '⚡ 3 min Blitz' : '⏱ 10 min Rapid'),
                    trailing: OutlinedButton(
                      onPressed: () => _acceptChallenge(
                        c['challenge_id'].toString(),
                        c['from_username'].toString(),
                        c['time_control'].toString(),
                      ),
                      child: const Text('Join'),
                    ),
                  ),
                )),
          ],
          const SizedBox(height: 14),
          const Text('Watch Live 1v1', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 14)),
          const SizedBox(height: 6),
          if (_liveMatches.isEmpty)
            const Card(
              child: Padding(
                padding: EdgeInsets.all(14),
                child: Text('No live 1v1 games right now.',
                    style: TextStyle(color: SheccColors.textMuted, fontSize: 12.5)),
              ),
            ),
          ..._liveMatches.map((m) {
            final w = m['white'] as Map<String, dynamic>;
            final b = m['black'] as Map<String, dynamic>;
            return Card(
              child: ListTile(
                leading: const Icon(Icons.visibility, color: SheccColors.accentCyan),
                title: Text('${w['username']} (${w['elo']}) vs ${b['username']} (${b['elo']})',
                    style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13)),
                subtitle: Text('${m['time_control']} · Move ${m['ply']} · ${m['spectator_count']} watching',
                    style: const TextStyle(fontSize: 11, color: SheccColors.textMuted)),
                trailing: ElevatedButton(
                  onPressed: () {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => MatchScreen(
                          api: widget.api,
                          mode: MatchMode.spectate,
                          title: 'Live: ${w['username']} vs ${b['username']}',
                          currentUser: _me!,
                          matchId: m['match_id'].toString(),
                        ),
                      ),
                    );
                  },
                  child: const Text('Watch'),
                ),
              ),
            );
          }),
        ],
      ),
    );
  }

  Widget _buildPlaygroundTab() {
    final ptmBots = _bots.where((b) => b['category'] == 'clone').toList();
    final ladderBots = _bots.where((b) => b['category'] == 'ladder').toList();

    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Row(
              children: [
                const Text('Play As:', style: TextStyle(fontWeight: FontWeight.w700)),
                const SizedBox(width: 12),
                ChoiceChip(
                  label: const Text('White'),
                  selected: _botColor == 'white',
                  onSelected: (_) => setState(() => _botColor = 'white'),
                ),
                const SizedBox(width: 8),
                ChoiceChip(
                  label: const Text('Black'),
                  selected: _botColor == 'black',
                  onSelected: (_) => setState(() => _botColor = 'black'),
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 10),
        if (_ptmDna != null) ...[
          _buildPtmDnaCard(),
          const SizedBox(height: 10),
        ],
        const Text('ptm Digital Chess Twin', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 14)),
        const SizedBox(height: 6),
        ...ptmBots.map((b) => Card(
              child: ListTile(
                leading: CircleAvatar(
                  backgroundColor: SheccColors.accentBlue.withValues(alpha: 0.2),
                  child: Image.asset('assets/pieces/wN.png', width: 26, height: 26),
                ),
                title: Text(b['name'].toString(), style: const TextStyle(fontWeight: FontWeight.w800)),
                subtitle: Text('Target ~${b['target_elo']} Elo · Unrated',
                    style: const TextStyle(fontSize: 11.5, color: SheccColors.textMuted)),
                trailing: ElevatedButton(
                  onPressed: () => _launchBot(b),
                  child: const Text('Play'),
                ),
              ),
            )),
        const SizedBox(height: 10),
        const Text('Engine Bots (200 → 2700)', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 14)),
        const SizedBox(height: 6),
        SizedBox(
          height: 116,
          child: ListView.separated(
            scrollDirection: Axis.horizontal,
            itemCount: ladderBots.length,
            separatorBuilder: (ctx, idx) => const SizedBox(width: 8),
            itemBuilder: (_, idx) {
              final b = ladderBots[idx];
              return SizedBox(
                width: 128,
                child: Card(
                  child: InkWell(
                    borderRadius: BorderRadius.circular(14),
                    onTap: () => _launchBot(b),
                    child: Padding(
                      padding: const EdgeInsets.all(10),
                      child: Column(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          Text('${b['target_elo']}',
                              style: const TextStyle(
                                  fontSize: 20, fontWeight: FontWeight.w900, color: SheccColors.accentCyan)),
                          const SizedBox(height: 4),
                          Text(b['name'].toString(),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 12)),
                          const Text('Tap to Play',
                              style: TextStyle(fontSize: 10, color: SheccColors.textMuted)),
                        ],
                      ),
                    ),
                  ),
                ),
              );
            },
          ),
        ),
        const SizedBox(height: 14),
        const Text('Boards & Tools', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 14)),
        const SizedBox(height: 8),
        GridView.count(
          crossAxisCount: 2,
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          mainAxisSpacing: 8,
          crossAxisSpacing: 8,
          childAspectRatio: 1.55,
          children: [
            _toolTile(
              icon: Icons.analytics_outlined,
              label: 'Analysis Board',
              color: SheccColors.accentCyan,
              onTap: () => Navigator.push(
                context,
                MaterialPageRoute(
                  builder: (_) => MatchScreen(
                    api: widget.api,
                    mode: MatchMode.analysis,
                    title: 'Analysis Board',
                    currentUser: _me!,
                  ),
                ),
              ),
            ),
            _toolTile(
              icon: Icons.dashboard_customize_outlined,
              label: 'Board Editor',
              color: SheccColors.accentAmber,
              onTap: () => Navigator.push(
                context,
                MaterialPageRoute(
                  builder: (_) => MatchScreen(
                    api: widget.api,
                    mode: MatchMode.boardEditor,
                    title: 'Board Editor',
                    currentUser: _me!,
                  ),
                ),
              ),
            ),
            _toolTile(
              icon: Icons.people_outline,
              label: 'Offline 1v1',
              color: SheccColors.onlineGreen,
              onTap: () => Navigator.push(
                context,
                MaterialPageRoute(
                  builder: (_) => MatchScreen(
                    api: widget.api,
                    mode: MatchMode.offline1v1,
                    title: 'Offline 1v1 (Pass & Play)',
                    currentUser: _me!,
                  ),
                ),
              ),
            ),
            _toolTile(
              icon: Icons.track_changes_outlined,
              label: 'Fix My Mistakes',
              color: SheccColors.dangerRed,
              onTap: _launchFixMyMistakes,
            ),
          ],
        ),
      ],
    );
  }

  Widget _buildPtmDnaCard() {
    final dna = _ptmDna!;
    final traits = (dna['traits'] as Map?) ?? {};
    final fid = (dna['fidelity'] as Map?) ?? {};
    final top1 = fid['top1_pct'];
    final top3 = fid['top3_pct'];
    final recElo = (dna['recent_rating'] as num?)?.round() ?? 840;
    final games = (dna['historical_games'] as num?)?.round() ?? 0;

    final aggr = ((traits['aggression'] as num?)?.toDouble() ?? 1.0) / 2.0;
    final qTrade = (traits['q_trade_rate'] as num?)?.toDouble() ?? 0.5;
    final castle = (traits['castle_rate'] as num?)?.toDouble() ?? 0.5;
    final capture = ((traits['capture_rate'] as num?)?.toDouble() ?? 0.2) * 2.5;

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.fingerprint, color: SheccColors.accentCyan, size: 18),
                const SizedBox(width: 6),
                const Expanded(
                  child: Text('ptm Chess DNA', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 13.5)),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                  decoration: BoxDecoration(
                    color: SheccColors.accentBlue.withValues(alpha: 0.22),
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Text(
                    '~$recElo Elo · $games g',
                    style: const TextStyle(color: SheccColors.accentCyan, fontSize: 11, fontWeight: FontWeight.w700),
                  ),
                ),
              ],
            ),
            if (top1 != null && top3 != null) ...[
              const SizedBox(height: 4),
              Text(
                'Clone Fidelity: $top1% Top-1 · $top3% Top-3 on recent holdout',
                style: const TextStyle(fontSize: 11, color: SheccColors.textMuted),
              ),
            ],
            const SizedBox(height: 10),
            _dnaBar('Aggression', aggr, SheccColors.dangerRed),
            _dnaBar('Queen Trades', qTrade, SheccColors.accentAmber),
            _dnaBar('Castling', castle, SheccColors.onlineGreen),
            _dnaBar('Captures', capture, SheccColors.accentCyan),
          ],
        ),
      ),
    );
  }

  Widget _dnaBar(String label, double ratio, Color color) {
    final pct = ratio.clamp(0.05, 1.0);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        children: [
          SizedBox(
            width: 92,
            child: Text(label, style: const TextStyle(fontSize: 11.5, color: SheccColors.textMuted)),
          ),
          Expanded(
            child: ClipRRect(
              borderRadius: BorderRadius.circular(4),
              child: LinearProgressIndicator(
                value: pct,
                minHeight: 7,
                backgroundColor: SheccColors.bgPanel,
                valueColor: AlwaysStoppedAnimation<Color>(color),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Future<void> _launchFixMyMistakes() async {
    try {
      final puzzles = await widget.api.getMistakePuzzles();
      if (!mounted) return;
      if (puzzles.isEmpty) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('No mistake puzzles returned by server yet.')),
        );
        return;
      }
      Navigator.push(
        context,
        MaterialPageRoute(
          builder: (_) => MatchScreen(
            api: widget.api,
            mode: MatchMode.puzzle,
            title: 'Fix My Mistakes',
            currentUser: _me!,
            puzzles: puzzles,
          ),
        ),
      );
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not load puzzles (push server update first): $e')),
        );
      }
    }
  }

  void _launchBot(Map<String, dynamic> b) {
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => MatchScreen(
          api: widget.api,
          mode: MatchMode.bot,
          title: b['name'].toString(),
          currentUser: _me!,
          botId: b['bot_id'].toString(),
          humanColor: _botColor,
        ),
      ),
    );
  }

  Widget _toolTile({
    required IconData icon,
    required String label,
    required Color color,
    required VoidCallback onTap,
  }) =>
      Card(
        child: InkWell(
          borderRadius: BorderRadius.circular(14),
          onTap: onTap,
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(icon, size: 30, color: color),
              const SizedBox(height: 6),
              Text(label, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13)),
            ],
          ),
        ),
      );
}
