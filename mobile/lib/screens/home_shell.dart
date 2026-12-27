import 'dart:async';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../services/api_client.dart';
import '../services/shecc_prefs.dart';
import '../theme.dart';
import '../widgets/chess_avatar.dart';
import '../widgets/error_dialog.dart';
import 'auth_screen.dart';
import 'friend_profile_screen.dart';
import 'match_screen.dart';
import 'openings_screen.dart';
import 'profile_screen.dart';

class HomeShell extends StatefulWidget {
  final SheccApiClient api;
  final VoidCallback onSignedOut;

  const HomeShell({super.key, required this.api, required this.onSignedOut});

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> with WidgetsBindingObserver {
  // 0 = Home (Offline-First), 1 = Play (Online 1v1), 2 = Learn (DNA/Puzzles), 3 = Account
  int _tabIndex = 0;
  bool _oneHandMode = false;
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

  static const Map<String, dynamic> _guestUser = {'id': 'offline', 'username': 'Guest'};

  bool get _signedIn => widget.api.token != null && _me != null;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _loadPublicData();
    if (widget.api.token != null) {
      _loadSignedInData();
    }
    _startPolling();
  }

  void _startPolling() {
    _pollTimer?.cancel();
    _pollTimer = Timer.periodic(const Duration(seconds: 15), (_) {
      if (widget.api.token != null) {
        widget.api.heartbeat();
        _refreshChallengeData();
      }
    });
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      _startPolling();
      if (widget.api.token != null) {
        _refreshChallengeData();
      }
    } else if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.hidden ||
        state == AppLifecycleState.detached) {
      _pollTimer?.cancel();
      _pollTimer = null;
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _pollTimer?.cancel();
    _presenceSub?.cancel();
    _presenceWs?.sink.close();
    super.dispose();
  }

  void _disconnectPresence() {
    _presenceSub?.cancel();
    _presenceWs?.sink.close();
    _presenceSub = null;
    _presenceWs = null;
  }

  void _connectPresence() {
    _disconnectPresence();
    if (widget.api.token == null) return;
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
                oneHandMode: _oneHandMode,
              ),
            ),
          );
        } else if (msg['type'] == 'challenge_received' || msg['type'] == 'friend_request') {
          _refreshChallengeData();
        }
      });
    } catch (_) {}
  }

  Future<void> _loadPublicData() async {
    try {
      final bots = await widget.api.getBots();
      if (mounted) setState(() => _bots = bots);
    } catch (_) {}
  }

  bool get _isAdminPtm => _signedIn && _me?['role'] == 'admin' && _me?['username'] == 'ptm';

  Future<void> _loadSignedInData() async {
    if (widget.api.token == null) return;
    try {
      final refreshed = await widget.api.refreshSession();
      final me = (refreshed['user'] as Map<String, dynamic>?) ?? await widget.api.getMe();
      if (!mounted) return;
      setState(() => _me = me);
      _connectPresence();
      await _refreshChallengeData();
      if (me['role'] == 'admin' && me['username'] == 'ptm') {
        try {
          final dna = await widget.api.getPtmDna();
          if (mounted) setState(() => _ptmDna = dna);
        } catch (_) {}
      } else if (mounted) {
        setState(() => _ptmDna = null);
      }
    } on ApiException catch (e) {
      if (e.statusCode == 401) {
        await widget.api.setToken(null);
        _disconnectPresence();
        if (mounted) setState(() { _me = null; _ptmDna = null; });
      }
    } catch (_) {
      // Offline / transient network error: keep saved token intact.
    }
  }

  Future<void> _refreshChallengeData() async {
    if (widget.api.token == null) return;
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
              oneHandMode: _oneHandMode,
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

  Future<void> _confirmSignOut() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: SheccColors.bgCard,
        title: const Text('Sign Out?'),
        content: const Text('Offline 1v1, Analysis, and Board Editor stay available while signed out.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: SheccColors.dangerRed),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Sign Out'),
          ),
        ],
      ),
    );
    if (ok != true) return;
    _disconnectPresence();
    await widget.api.setToken(null);
    if (!mounted) return;
    setState(() {
      _me = null;
      _friends = [];
      _incomingChallenges = [];
      _openChallenges = [];
    });
    widget.onSignedOut();
  }

  @override
  Widget build(BuildContext context) {
    final destinations = const [
      NavigationDestination(
        icon: Icon(Icons.home_outlined),
        selectedIcon: Icon(Icons.home_rounded, color: SheccColors.accentCyan),
        label: 'Home',
      ),
      NavigationDestination(
        icon: Icon(Icons.flash_on_outlined),
        selectedIcon: Icon(Icons.flash_on_rounded, color: SheccColors.accentCyan),
        label: 'Play',
      ),
      NavigationDestination(
        icon: Icon(Icons.build_outlined),
        selectedIcon: Icon(Icons.build_rounded, color: SheccColors.accentBlue),
        label: 'Tools',
      ),
      NavigationDestination(
        icon: Icon(Icons.person_outline),
        selectedIcon: Icon(Icons.person_rounded, color: SheccColors.accentCyan),
        label: 'Account',
      ),
    ];

    final content = Column(
      children: [
        _buildTopBar(),
        Expanded(child: _buildCurrentTab()),
      ],
    );

    return LayoutBuilder(
      builder: (ctx, constraints) {
        final isWide = constraints.maxWidth >= 700;
        return Scaffold(
          body: SafeArea(
            child: isWide
                ? Row(
                    children: [
                      NavigationRail(
                        backgroundColor: SheccColors.bgPanel,
                        selectedIndex: _tabIndex,
                        onDestinationSelected: (i) => setState(() => _tabIndex = i),
                        labelType: NavigationRailLabelType.all,
                        indicatorColor: SheccColors.accentBlue.withValues(alpha: 0.25),
                        destinations: const [
                          NavigationRailDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home_rounded), label: Text('Home')),
                          NavigationRailDestination(icon: Icon(Icons.flash_on_outlined), selectedIcon: Icon(Icons.flash_on_rounded), label: Text('Play')),
                          NavigationRailDestination(icon: Icon(Icons.build_outlined), selectedIcon: Icon(Icons.build_rounded), label: Text('Tools')),
                          NavigationRailDestination(icon: Icon(Icons.person_outline), selectedIcon: Icon(Icons.person_rounded), label: Text('Account')),
                        ],
                      ),
                      const VerticalDivider(width: 1, color: SheccColors.border),
                      Expanded(child: content),
                    ],
                  )
                : content,
          ),
          bottomNavigationBar: isWide
              ? null
              : NavigationBar(
                  backgroundColor: SheccColors.bgPanel,
                  indicatorColor: SheccColors.accentBlue.withValues(alpha: 0.25),
                  selectedIndex: _tabIndex,
                  onDestinationSelected: (i) => setState(() => _tabIndex = i),
                  destinations: destinations,
                ),
        );
      },
    );
  }

  Widget _buildTopBar() {
    final user = _me;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
      decoration: const BoxDecoration(
        color: SheccColors.bgPanel,
        border: Border(bottom: BorderSide(color: SheccColors.border)),
      ),
      child: Row(
        children: [
          ClipRRect(
            borderRadius: BorderRadius.circular(8),
            child: Image.asset('assets/shecc_icon.png', width: 30, height: 30, fit: BoxFit.cover),
          ),
          const SizedBox(width: 8),
          const Text(
            'Shecc',
            style: TextStyle(fontSize: 18, fontWeight: FontWeight.w900, color: SheccColors.accentCyan),
          ),
          const Spacer(),
          IconButton(
            visualDensity: VisualDensity.compact,
            tooltip: 'One-Hand Mode',
            onPressed: () => setState(() => _oneHandMode = !_oneHandMode),
            icon: Icon(
              _oneHandMode ? Icons.pan_tool_alt : Icons.pan_tool_alt_outlined,
              color: _oneHandMode ? SheccColors.accentCyan : SheccColors.textMuted,
              size: 20,
            ),
          ),
          if (_signedIn && user != null) ...[
            _eloPill('⚡ ${user['elo_blitz'] ?? 400}', SheccColors.accentAmber),
            const SizedBox(width: 6),
            InkWell(
              onTap: () => setState(() => _tabIndex = 3),
              child: SheccAvatar(
                username: user['username'].toString(),
                avatarUrl: widget.api.resolveUrl(user['avatar_url']?.toString()),
                radius: 15,
                isOnline: true,
              ),
            ),
          ] else
            TextButton.icon(
              onPressed: () => setState(() => _tabIndex = 3),
              icon: const Icon(Icons.login_rounded, size: 16),
              label: const Text('Sign In'),
            ),
        ],
      ),
    );
  }

  Widget _buildCurrentTab() {
    switch (_tabIndex) {
      case 0:
        return _buildHomeTab();
      case 1:
        return _buildPlayOnlineTab();
      case 2:
        return _buildLearnTab();
      default:
        return _buildAccountTab();
    }
  }

  Widget _eloPill(String label, Color col) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
        decoration: BoxDecoration(
          color: col.withValues(alpha: 0.16),
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: col.withValues(alpha: 0.45)),
        ),
        child: Text(label, style: TextStyle(fontWeight: FontWeight.w800, fontSize: 11, color: col)),
      );

  // ---------------- TAB 0: HOME (CLEAN & FOCUSED PLAY) ----------------
  Widget _buildHomeTab() {
    final ptmBots = _bots.where((b) => b['category'] == 'clone').toList();
    final ladderBots = _bots.where((b) => b['category'] == 'ladder').toList();

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        const Text('Play a Game', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
        const SizedBox(height: 10),
        Row(
          children: [
            Expanded(
              child: _toolTile(
                icon: Icons.people_outline,
                label: 'Offline 1v1',
                color: SheccColors.onlineGreen,
                onTap: () => _openTool(MatchMode.offline1v1, 'Offline 1v1 (Pass & Play)'),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: _toolTile(
                icon: Icons.flash_on_outlined,
                label: 'Online Arena',
                color: SheccColors.accentBlue,
                onTap: () => setState(() => _tabIndex = 1),
              ),
            ),
          ],
        ),
        const SizedBox(height: 18),
        Row(
          children: [
            const Expanded(
              child: Text('Play vs Bots', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15)),
            ),
            ChoiceChip(
              visualDensity: VisualDensity.compact,
              label: const Text('White', style: TextStyle(fontSize: 11.5)),
              selected: _botColor == 'white',
              onSelected: (_) => setState(() => _botColor = 'white'),
            ),
            const SizedBox(width: 6),
            ChoiceChip(
              visualDensity: VisualDensity.compact,
              label: const Text('Black', style: TextStyle(fontSize: 11.5)),
              selected: _botColor == 'black',
              onSelected: (_) => setState(() => _botColor = 'black'),
            ),
          ],
        ),
        const SizedBox(height: 8),
        if (ptmBots.isNotEmpty) ...[
          ...ptmBots.map((b) => Card(
                child: ListTile(
                  leading: CircleAvatar(
                    backgroundColor: SheccColors.accentBlue.withValues(alpha: 0.2),
                    child: Image.asset('assets/pieces/wN.png', width: 26, height: 26),
                  ),
                  title: Text(b['name'].toString(), style: const TextStyle(fontWeight: FontWeight.w800)),
                  subtitle: Text('Target ~${b['target_elo']} Elo · Pre-move ready',
                      style: const TextStyle(fontSize: 11.5, color: SheccColors.textMuted)),
                  trailing: ElevatedButton(
                    onPressed: () => _launchBot(b),
                    child: const Text('Play'),
                  ),
                ),
              )),
          const SizedBox(height: 10),
        ],
        if (ladderBots.isNotEmpty) ...[
          const Text('Engine Bots (200 → 2700)', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 14)),
          const SizedBox(height: 6),
          SizedBox(
            height: 114,
            child: ListView.separated(
              scrollDirection: Axis.horizontal,
              itemCount: ladderBots.length,
              separatorBuilder: (ctx, idx) => const SizedBox(width: 8),
              itemBuilder: (_, idx) {
                final b = ladderBots[idx];
                return SizedBox(
                  width: 124,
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
        ],
      ],
    );
  }

  // ---------------- TAB 1: PLAY (ONLINE 1v1) ----------------
  Widget _buildPlayOnlineTab() {
    if (!_signedIn) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Card(
            child: Padding(
              padding: const EdgeInsets.all(20),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Icon(Icons.flash_on_rounded, size: 42, color: SheccColors.accentAmber),
                  const SizedBox(height: 10),
                  const Text('Online 1v1 Arena', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
                  const SizedBox(height: 6),
                  const Text(
                    'Sign in to challenge friends (3m / 10m), track Elo, and watch live games. Offline 1v1, Analysis & Editor are always free on Home.',
                    textAlign: TextAlign.center,
                    style: TextStyle(fontSize: 12.5, color: SheccColors.textMuted),
                  ),
                  const SizedBox(height: 14),
                  ElevatedButton.icon(
                    onPressed: () => setState(() => _tabIndex = 3),
                    icon: const Icon(Icons.login_rounded, size: 18),
                    label: const Text('Sign In / Create Account'),
                  ),
                ],
              ),
            ),
          ),
        ),
      );
    }

    return RefreshIndicator(
      onRefresh: _refreshChallengeData,
      child: ListView(
        padding: const EdgeInsets.all(14),
        children: [
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              ElevatedButton.icon(
                onPressed: () => _sendChallenge(tc: '60+0'),
                icon: const Icon(Icons.electric_bolt, size: 17),
                label: const Text('1+0 Bullet'),
              ),
              ElevatedButton.icon(
                onPressed: () => _sendChallenge(tc: '180+0'),
                icon: const Icon(Icons.bolt, size: 17),
                label: const Text('3+0 Blitz'),
              ),
              ElevatedButton.icon(
                onPressed: () => _sendChallenge(tc: '180+2'),
                icon: const Icon(Icons.speed, size: 17),
                label: const Text('3+2 Blitz'),
              ),
              OutlinedButton.icon(
                onPressed: () => _sendChallenge(tc: '600+0'),
                icon: const Icon(Icons.timer, size: 17),
                label: const Text('10+0 Rapid'),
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
                child: Text('Open Account → Profile to add friends.',
                    style: TextStyle(color: SheccColors.textMuted, fontSize: 12.5)),
              ),
            ),
          ..._friends.map((f) => Card(
                child: ListTile(
                  onTap: () => Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (_) => FriendProfileScreen(
                        api: widget.api,
                        currentUser: _me!,
                        friendUsername: f['username'].toString(),
                        oneHandMode: _oneHandMode,
                        onChallenge: (tc) => _sendChallenge(toUser: f['username'].toString(), tc: tc),
                      ),
                    ),
                  ),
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
                title: Text('${w['username']} vs ${b['username']}',
                    style: const TextStyle(fontWeight: FontWeight.w700)),
                subtitle: Text('${m['time_control']} · ${m['spectator_count'] ?? 0} watching',
                    style: const TextStyle(fontSize: 11.5, color: SheccColors.textMuted)),
                trailing: OutlinedButton(
                  onPressed: () => Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (_) => MatchScreen(
                        api: widget.api,
                        mode: MatchMode.spectate,
                        title: 'Watch: ${w['username']} vs ${b['username']}',
                        currentUser: _me!,
                        matchId: m['match_id'].toString(),
                        oneHandMode: _oneHandMode,
                      ),
                    ),
                  ),
                  child: const Text('Watch'),
                ),
              ),
            );
          }),
        ],
      ),
    );
  }

  // ---------------- TAB 2: TOOLS (NO DUPLICATES, PRIVATE MISTAKES) ----------------
  Widget _buildLearnTab() {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        const Text('Analysis & Training Tools', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
        const SizedBox(height: 10),
        Card(
          child: ListTile(
            leading: const Icon(Icons.analytics_outlined, color: SheccColors.accentCyan, size: 30),
            title: const Text('Analysis Board', style: TextStyle(fontWeight: FontWeight.w800)),
            subtitle: const Text('Depth-14 Stockfish eval bar & best-move arrow'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => _openTool(MatchMode.analysis, 'Analysis Board'),
          ),
        ),
        const SizedBox(height: 6),
        Card(
          child: ListTile(
            leading: const Icon(Icons.dashboard_customize_outlined, color: SheccColors.accentAmber, size: 30),
            title: const Text('Board Editor', style: TextStyle(fontWeight: FontWeight.w800)),
            subtitle: const Text('Build any custom position and analyze'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => _openTool(MatchMode.boardEditor, 'Board Editor'),
          ),
        ),
        const SizedBox(height: 6),
        Card(
          child: ListTile(
            leading: const Icon(Icons.track_changes_outlined, color: SheccColors.dangerRed, size: 30),
            title: const Text('My Mistakes', style: TextStyle(fontWeight: FontWeight.w800)),
            subtitle: Text(_signedIn
                ? 'Private puzzles mined from your own reviewed games'
                : 'Sign in on Account to train on your own mistakes'),
            trailing: const Icon(Icons.chevron_right),
            onTap: _launchFixMyMistakes,
          ),
        ),
        const SizedBox(height: 6),
        Card(
          child: ListTile(
            leading: const Icon(Icons.menu_book_outlined, color: SheccColors.onlineGreen, size: 30),
            title: const Text('My Openings', style: TextStyle(fontWeight: FontWeight.w800)),
            subtitle: const Text('Opening lines and win/draw/loss rates from your games'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () {
              if (!_signedIn) {
                ScaffoldMessenger.of(context).showSnackBar(
                  const SnackBar(content: Text('Sign in on the Account tab to view your openings.')),
                );
                setState(() => _tabIndex = 3);
                return;
              }
              Navigator.push(
                context,
                MaterialPageRoute(builder: (_) => OpeningsScreen(api: widget.api)),
              );
            },
          ),
        ),
        if (_isAdminPtm && _ptmDna != null) ...[
          const SizedBox(height: 14),
          const Text('Admin Only', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 12, color: SheccColors.accentAmber)),
          const SizedBox(height: 4),
          _buildPtmDnaCard(),
        ],
      ],
    );
  }

  // ---------------- TAB 3: ACCOUNT (SIGN IN / PROFILE / ADMIN) ----------------
  Widget _buildAccountTab() {
    if (!_signedIn) {
      return AuthScreen(
        api: widget.api,
        onAuthenticated: () async {
          await _loadSignedInData();
          if (mounted) setState(() => _tabIndex = 1);
        },
      );
    }

    final user = _me!;
    final isAdm = user['role'] == 'admin';
    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Row(
              children: [
                SheccAvatar(
                  username: user['username'].toString(),
                  avatarUrl: widget.api.resolveUrl(user['avatar_url']?.toString()),
                  radius: 28,
                  isOnline: true,
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(user['username'].toString(),
                          style: const TextStyle(fontSize: 19, fontWeight: FontWeight.w900)),
                      Text(
                        isAdm ? 'ADMIN · ${user['email'] ?? ''}' : (user['email']?.toString() ?? ''),
                        style: TextStyle(
                          fontSize: 12,
                          color: isAdm ? SheccColors.accentAmber : SheccColors.textMuted,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 10),
        Card(
          child: ListTile(
            leading: const Icon(Icons.manage_accounts_outlined, color: SheccColors.accentCyan),
            title: const Text('Profile, Friends, History & Admin', style: TextStyle(fontWeight: FontWeight.w800)),
            subtitle: const Text('Manage avatar, friends, game review & users'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => Navigator.push(
              context,
              MaterialPageRoute(
                builder: (_) => ProfileScreen(
                  api: widget.api,
                  initialUser: user,
                  onProfileChanged: _loadSignedInData,
                  onSignedOut: () {
                    _disconnectPresence();
                    setState(() => _me = null);
                    widget.onSignedOut();
                  },
                ),
              ),
            ),
          ),
        ),
        const SizedBox(height: 8),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Board Theme', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 13.5)),
                const SizedBox(height: 8),
                ValueListenableBuilder<String>(
                  valueListenable: SheccPrefs.boardKey,
                  builder: (_, cur, _) => Wrap(
                    spacing: 8,
                    runSpacing: 6,
                    children: [
                      ChoiceChip(
                        label: const Text('Midnight'),
                        selected: cur == 'midnight',
                        onSelected: (_) => SheccPrefs.setBoard('midnight'),
                      ),
                      ChoiceChip(
                        label: const Text('Royal Rosewood'),
                        selected: cur == 'royalWood',
                        onSelected: (_) => SheccPrefs.setBoard('royalWood'),
                      ),
                      ChoiceChip(
                        label: const Text('Tournament B&W'),
                        selected: cur == 'tournamentBW',
                        onSelected: (_) => SheccPrefs.setBoard('tournamentBW'),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
        ValueListenableBuilder<bool>(
          valueListenable: SheccPrefs.hapticsEnabled,
          builder: (_, enabled, _) => SwitchListTile(
            value: enabled,
            onChanged: (v) => SheccPrefs.setHaptics(v),
            title: const Text('Move Haptics', style: TextStyle(fontWeight: FontWeight.w700)),
            subtitle: const Text('Subtle vibration on moves, checks & captures'),
          ),
        ),
        SwitchListTile(
          value: _oneHandMode,
          onChanged: (v) => setState(() => _oneHandMode = v),
          title: const Text('One-Hand Mode', style: TextStyle(fontWeight: FontWeight.w700)),
          subtitle: const Text('Lowers the board into thumb reach on portrait phones'),
        ),
        const SizedBox(height: 12),
        OutlinedButton.icon(
          onPressed: _confirmSignOut,
          icon: const Icon(Icons.logout_rounded, color: SheccColors.dangerRed),
          label: const Text('Sign Out', style: TextStyle(color: SheccColors.dangerRed)),
        ),
      ],
    );
  }

  void _openTool(MatchMode mode, String title) {
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => MatchScreen(
          api: widget.api,
          mode: mode,
          title: title,
          currentUser: _me ?? _guestUser,
          oneHandMode: _oneHandMode,
        ),
      ),
    );
  }

  void _launchBot(Map<String, dynamic> b) {
    if (!_signedIn) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Sign in on the Account tab to play server bots.')),
      );
      setState(() => _tabIndex = 3);
      return;
    }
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
          oneHandMode: _oneHandMode,
        ),
      ),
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
    if (!_signedIn) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Sign in on the Account tab to train on your own mistakes.')),
      );
      setState(() => _tabIndex = 3);
      return;
    }
    try {
      final puzzles = await widget.api.getMyMistakes();
      if (!mounted) return;
      if (puzzles.isEmpty) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('No reviewed mistakes yet — run Game Review on your games first!')),
        );
        return;
      }
      Navigator.push(
        context,
        MaterialPageRoute(
          builder: (_) => MatchScreen(
            api: widget.api,
            mode: MatchMode.puzzle,
            title: 'My Mistakes',
            currentUser: _me!,
            puzzles: puzzles,
            oneHandMode: _oneHandMode,
          ),
        ),
      );
    } catch (e) {
      if (mounted) {
        showCopyableError(context, 'Could Not Load Mistakes', e);
      }
    }
  }

  Widget _toolTile({
    required IconData icon,
    required String label,
    required Color color,
    required VoidCallback onTap,
  }) =>
      Card(
        child: InkWell(
          borderRadius: BorderRadius.circular(10),
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 18, horizontal: 10),
            child: Column(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Icon(icon, size: 30, color: color),
                const SizedBox(height: 8),
                Text(label, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13.5)),
              ],
            ),
          ),
        ),
      );
}
