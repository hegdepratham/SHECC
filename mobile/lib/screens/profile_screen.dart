import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

import '../services/api_client.dart';
import '../theme.dart';
import '../widgets/chess_avatar.dart';
import 'friend_profile_screen.dart';
import 'match_screen.dart';

class ProfileScreen extends StatefulWidget {
  final SheccApiClient api;
  final Map<String, dynamic> initialUser;
  final VoidCallback onProfileChanged;
  final VoidCallback onSignedOut;

  const ProfileScreen({
    super.key,
    required this.api,
    required this.initialUser,
    required this.onProfileChanged,
    required this.onSignedOut,
  });

  @override
  State<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends State<ProfileScreen> {
  late Map<String, dynamic> _user;
  List<dynamic> _friends = [];
  List<dynamic> _pendingIn = [];
  List<dynamic> _games = [];
  List<dynamic> _adminUsers = [];
  bool _loading = true;
  final _addFriendCtrl = TextEditingController();

  @override
  void initState() {
    super.initState();
    _user = Map<String, dynamic>.from(widget.initialUser);
    _refresh();
  }

  @override
  void dispose() {
    _addFriendCtrl.dispose();
    super.dispose();
  }

  Future<void> _refresh() async {
    setState(() => _loading = true);
    try {
      final me = await widget.api.getMe();
      final fr = await widget.api.getFriends();
      final gm = await widget.api.getMyGames();
      List<dynamic> admUsers = [];
      if (me['role'] == 'admin' && me['username'] == 'ptm') {
        try {
          admUsers = await widget.api.getAdminUsers();
        } catch (_) {}
      }
      if (!mounted) return;
      setState(() {
        _user = me;
        _friends = (fr['friends'] as List<dynamic>?) ?? [];
        _pendingIn = (fr['pending_incoming'] as List<dynamic>?) ?? [];
        _games = gm;
        _adminUsers = admUsers;
      });
    } catch (_) {} finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _pickAndUploadAvatar() async {
    final picker = ImagePicker();
    final picked = await picker.pickImage(source: ImageSource.gallery, maxWidth: 512, imageQuality: 85);
    if (picked == null) return;
    try {
      final bytes = await picked.readAsBytes();
      await widget.api.uploadAvatar(bytes, picked.name);
      await _refresh();
      widget.onProfileChanged();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Avatar upload failed: $e')));
      }
    }
  }

  Future<void> _sendFriendReq() async {
    final target = _addFriendCtrl.text.trim();
    if (target.isEmpty) return;
    try {
      await widget.api.requestFriend(target);
      _addFriendCtrl.clear();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Friend request sent to $target')));
      }
      await _refresh();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString())));
      }
    }
  }

  String _formatCreatedAt(String? iso) {
    if (iso == null || iso.isEmpty) return 'Unknown';
    final dt = DateTime.tryParse(iso)?.toLocal();
    if (dt == null) return iso;
    final y = dt.year;
    final m = dt.month.toString().padLeft(2, '0');
    final d = dt.day.toString().padLeft(2, '0');
    final hh = dt.hour.toString().padLeft(2, '0');
    final mm = dt.minute.toString().padLeft(2, '0');
    return '$y-$m-$d $hh:$mm';
  }

  @override
  Widget build(BuildContext context) {
    final username = _user['username']?.toString() ?? 'player';
    final isAdmin = _user['role'] == 'admin';
    final avUrl = widget.api.resolveUrl(_user['avatar_url']?.toString());

    return Scaffold(
      appBar: AppBar(
        title: const Text('Profile, Friends & History'),
        actions: [
          IconButton(
            onPressed: () async {
              final confirm = await showDialog<bool>(
                context: context,
                builder: (ctx) => AlertDialog(
                  backgroundColor: SheccColors.bgCard,
                  title: const Text('Sign Out?'),
                  content: const Text('You can still use Offline 1v1, Analysis, and Board Editor while signed out.'),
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
              if (confirm != true) return;
              await widget.api.setToken(null);
              if (context.mounted) {
                Navigator.pop(context);
                widget.onSignedOut();
              }
            },
            icon: const Icon(Icons.logout_rounded, color: SheccColors.dangerRed),
            tooltip: 'Sign Out',
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _refresh,
        child: ListView(
          padding: const EdgeInsets.all(14),
          children: [
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  children: [
                    Row(
                      children: [
                        Stack(
                          children: [
                            SheccAvatar(username: username, avatarUrl: avUrl, radius: 34, isOnline: true),
                            Positioned(
                              right: -4,
                              top: -4,
                              child: InkWell(
                                onTap: _pickAndUploadAvatar,
                                child: Container(
                                  padding: const EdgeInsets.all(5),
                                  decoration: const BoxDecoration(
                                    color: SheccColors.accentBlue,
                                    shape: BoxShape.circle,
                                  ),
                                  child: const Icon(Icons.camera_alt, size: 14, color: Colors.white),
                                ),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(width: 14),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                children: [
                                  Text(username, style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w900)),
                                  const SizedBox(width: 8),
                                  Container(
                                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                                    decoration: BoxDecoration(
                                      color: (isAdmin ? SheccColors.accentAmber : SheccColors.accentBlue)
                                          .withValues(alpha: 0.2),
                                      borderRadius: BorderRadius.circular(10),
                                    ),
                                    child: Text(
                                      isAdmin ? 'ADMIN' : 'USER',
                                      style: TextStyle(
                                        fontSize: 10,
                                        fontWeight: FontWeight.w800,
                                        color: isAdmin ? SheccColors.accentAmber : SheccColors.accentCyan,
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                              const SizedBox(height: 4),
                              Text(
                                'Member since: ${_formatCreatedAt(_user['created_at']?.toString())}',
                                style: const TextStyle(color: SheccColors.textMuted, fontSize: 12),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 14),
                    Row(
                      children: [
                        _eloTile('⚡ 3m Blitz Elo', _user['elo_blitz'] ?? 400, _user['perf_elo_blitz'] ?? 400, SheccColors.accentAmber),
                        const SizedBox(width: 10),
                        _eloTile('⏱ 10m Rapid Elo', _user['elo_rapid'] ?? 400, _user['perf_elo_rapid'] ?? 400, SheccColors.accentCyan),
                      ],
                    ),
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
                    const Text('Friends', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800)),
                    const SizedBox(height: 8),
                    Row(
                      children: [
                        Expanded(
                          child: TextField(
                            controller: _addFriendCtrl,
                            decoration: const InputDecoration(
                              hintText: 'Add friend username...',
                              isDense: true,
                            ),
                          ),
                        ),
                        const SizedBox(width: 8),
                        ElevatedButton(onPressed: _sendFriendReq, child: const Text('Add')),
                      ],
                    ),
                    if (_pendingIn.isNotEmpty) ...[
                      const SizedBox(height: 10),
                      ..._pendingIn.map((p) => ListTile(
                            dense: true,
                            leading: SheccAvatar(
                              username: p['username'].toString(),
                              avatarUrl: widget.api.resolveUrl(p['avatar_url']?.toString()),
                              radius: 16,
                            ),
                            title: Text(p['username'].toString()),
                            subtitle: const Text('Friend Request', style: TextStyle(fontSize: 11)),
                            trailing: Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                IconButton(
                                  icon: const Icon(Icons.check_circle, color: SheccColors.onlineGreen),
                                  onPressed: () async {
                                    await widget.api.acceptFriend(p['friendship_id'].toString());
                                    await _refresh();
                                  },
                                ),
                                IconButton(
                                  icon: const Icon(Icons.cancel, color: SheccColors.dangerRed),
                                  onPressed: () async {
                                    await widget.api.declineFriend(p['friendship_id'].toString());
                                    await _refresh();
                                  },
                                ),
                              ],
                            ),
                          )),
                    ],
                    const SizedBox(height: 6),
                    if (_friends.isEmpty && !_loading)
                      const Padding(
                        padding: EdgeInsets.symmetric(vertical: 8),
                        child: Text('No friends added yet.', style: TextStyle(color: SheccColors.textMuted, fontSize: 12)),
                      ),
                    ..._friends.map((f) => ListTile(
                          dense: true,
                          onTap: () => Navigator.push(
                            context,
                            MaterialPageRoute(
                              builder: (_) => FriendProfileScreen(
                                api: widget.api,
                                currentUser: _user,
                                friendUsername: f['username'].toString(),
                              ),
                            ),
                          ),
                          leading: SheccAvatar(
                            username: f['username'].toString(),
                            avatarUrl: widget.api.resolveUrl(f['avatar_url']?.toString()),
                            radius: 17,
                            isOnline: f['is_online'] == true,
                          ),
                          title: Text(f['username'].toString(), style: const TextStyle(fontWeight: FontWeight.w700)),
                          subtitle: Text(
                            f['is_online'] == true ? 'Online now' : 'Offline',
                            style: TextStyle(
                              fontSize: 11,
                              color: f['is_online'] == true ? SheccColors.onlineGreen : SheccColors.textMuted,
                            ),
                          ),
                          trailing: Text(
                            '⚡${f['elo_blitz']}  ⏱${f['elo_rapid']}',
                            style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 12),
                          ),
                        )),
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
                    const Text('Games History (Tap for Review)', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800)),
                    const SizedBox(height: 8),
                    if (_games.isEmpty)
                      const Text('No saved games yet.', style: TextStyle(color: SheccColors.textMuted, fontSize: 12)),
                    ..._games.map((g) {
                      final bot = g['bot_id']?.toString();
                      final label = bot != null ? 'vs $bot' : g['mode'].toString();
                      return ListTile(
                        dense: true,
                        leading: Container(
                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                          decoration: BoxDecoration(
                            color: SheccColors.bgPanel,
                            borderRadius: BorderRadius.circular(8),
                            border: Border.all(color: SheccColors.border),
                          ),
                          child: Text(g['result'].toString(), style: const TextStyle(fontWeight: FontWeight.w800)),
                        ),
                        title: Text(label, style: const TextStyle(fontWeight: FontWeight.w700)),
                        subtitle: Text('${g['termination']} • ${g['is_rated'] == true ? 'Rated' : 'Unrated'}',
                            style: const TextStyle(fontSize: 11, color: SheccColors.textMuted)),
                        trailing: const Icon(Icons.auto_awesome, color: SheccColors.accentCyan, size: 18),
                        onTap: () {
                          Navigator.push(
                            context,
                            MaterialPageRoute(
                              builder: (_) => MatchScreen(
                                api: widget.api,
                                mode: MatchMode.reviewReplay,
                                title: 'Game Review ($label)',
                                currentUser: _user,
                                reviewGameId: g['id'].toString(),
                              ),
                            ),
                          );
                        },
                      );
                    }),
                  ],
                ),
              ),
            ),
            if (_user['role'] == 'admin' && _user['username'] == 'ptm') ...[
              const SizedBox(height: 12),
              _buildAdminUsersCard(),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildAdminUsersCard() => Card(
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Icon(Icons.admin_panel_settings, color: SheccColors.accentAmber, size: 19),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text(
                      'Admin: Users (${_adminUsers.length})',
                      style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w800),
                    ),
                  ),
                  TextButton.icon(
                    onPressed: () => _showAdminUserDialog(null),
                    icon: const Icon(Icons.person_add_alt_1, size: 16),
                    label: const Text('Add'),
                  ),
                ],
              ),
              const SizedBox(height: 2),
              const Text(
                'Passwords are one-way hashed (PBKDF2) and cannot be viewed; edit to reset.',
                style: TextStyle(fontSize: 11, color: SheccColors.textMuted),
              ),
              const SizedBox(height: 8),
              if (_adminUsers.isEmpty)
                const Text(
                  'No user list returned yet (push server update to enable /admin/users).',
                  style: TextStyle(fontSize: 12, color: SheccColors.textMuted),
                )
              else
                ..._adminUsers.map((u) {
                  final isAdm = u['role'] == 'admin';
                  final rowMap = Map<String, dynamic>.from(u as Map);
                  return ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    leading: SheccAvatar(
                      username: rowMap['username'].toString(),
                      avatarUrl: widget.api.resolveUrl(rowMap['avatar_url']?.toString()),
                      radius: 17,
                      isOnline: rowMap['is_online'] == true,
                    ),
                    title: Row(
                      children: [
                        Flexible(
                          child: Text(
                            rowMap['username'].toString(),
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(fontWeight: FontWeight.w800),
                          ),
                        ),
                        if (isAdm) ...[
                          const SizedBox(width: 6),
                          const Text('ADMIN', style: TextStyle(fontSize: 10, fontWeight: FontWeight.w800, color: SheccColors.accentAmber)),
                        ],
                      ],
                    ),
                    subtitle: Text(
                      '${rowMap['email'] ?? ''}\n${rowMap['phone'] ?? ''} · ⚡${rowMap['elo_blitz']} ⏱${rowMap['elo_rapid']} · ${_formatCreatedAt(rowMap['created_at']?.toString())}',
                      style: const TextStyle(fontSize: 11, color: SheccColors.textMuted),
                    ),
                    trailing: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        IconButton(
                          tooltip: 'Edit user',
                          visualDensity: VisualDensity.compact,
                          icon: const Icon(Icons.edit_outlined, size: 18, color: SheccColors.accentCyan),
                          onPressed: () => _showAdminUserDialog(rowMap),
                        ),
                        if (!isAdm)
                          IconButton(
                            tooltip: 'Delete user',
                            visualDensity: VisualDensity.compact,
                            icon: const Icon(Icons.delete_outline, size: 18, color: SheccColors.dangerRed),
                            onPressed: () => _confirmDeleteUser(rowMap),
                          ),
                      ],
                    ),
                  );
                }),
            ],
          ),
        ),
      );

  Future<void> _showAdminUserDialog(Map<String, dynamic>? existing) async {
    final isEdit = existing != null;
    final unCtrl = TextEditingController(text: existing?['username']?.toString() ?? '');
    final emCtrl = TextEditingController(text: existing?['email']?.toString() ?? '');
    final phCtrl = TextEditingController(text: existing?['phone']?.toString() ?? '');
    final pwCtrl = TextEditingController();
    final blitzCtrl = TextEditingController(text: (existing?['elo_blitz'] ?? 400).toString());
    final rapidCtrl = TextEditingController(text: (existing?['elo_rapid'] ?? 400).toString());
    bool verified = existing?['email_verified'] != false;

    final saved = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDlg) => AlertDialog(
          title: Text(isEdit ? 'Edit ${existing['username']}' : 'Add User'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(controller: unCtrl, decoration: const InputDecoration(labelText: 'Username', isDense: true)),
                const SizedBox(height: 8),
                TextField(controller: emCtrl, decoration: const InputDecoration(labelText: 'Email', isDense: true)),
                const SizedBox(height: 8),
                TextField(controller: phCtrl, decoration: const InputDecoration(labelText: 'Phone (+country code)', isDense: true)),
                const SizedBox(height: 8),
                TextField(
                  controller: pwCtrl,
                  obscureText: true,
                  decoration: InputDecoration(
                    labelText: isEdit ? 'New Password (optional reset)' : 'Password (min 8 chars)',
                    isDense: true,
                  ),
                ),
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: blitzCtrl,
                        keyboardType: TextInputType.number,
                        decoration: const InputDecoration(labelText: 'Blitz Elo', isDense: true),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: TextField(
                        controller: rapidCtrl,
                        keyboardType: TextInputType.number,
                        decoration: const InputDecoration(labelText: 'Rapid Elo', isDense: true),
                      ),
                    ),
                  ],
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  dense: true,
                  title: const Text('Email verified'),
                  value: verified,
                  onChanged: (v) => setDlg(() => verified = v),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: Text(isEdit ? 'Save' : 'Create')),
          ],
        ),
      ),
    );

    if (saved == true && mounted) {
      try {
        final bElo = int.tryParse(blitzCtrl.text.trim()) ?? 400;
        final rElo = int.tryParse(rapidCtrl.text.trim()) ?? 400;
        if (isEdit) {
          await widget.api.updateAdminUser(
            existing['id'].toString(),
            username: unCtrl.text.trim(),
            email: emCtrl.text.trim(),
            phone: phCtrl.text.trim(),
            newPassword: pwCtrl.text.isEmpty ? null : pwCtrl.text,
            emailVerified: verified,
            eloBlitz: bElo,
            eloRapid: rElo,
          );
        } else {
          await widget.api.createAdminUser(
            username: unCtrl.text.trim(),
            email: emCtrl.text.trim(),
            phone: phCtrl.text.trim(),
            password: pwCtrl.text,
            emailVerified: verified,
            eloBlitz: bElo,
            eloRapid: rElo,
          );
        }
        await _refresh();
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(isEdit ? 'User updated.' : 'User created.')),
          );
        }
      } catch (e) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Admin error: $e')));
        }
      }
    }
    unCtrl.dispose();
    emCtrl.dispose();
    phCtrl.dispose();
    pwCtrl.dispose();
    blitzCtrl.dispose();
    rapidCtrl.dispose();
  }

  Future<void> _confirmDeleteUser(Map<String, dynamic> target) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Delete ${target['username']}?'),
        content: const Text('This removes the account, friendships, and pending challenges permanently.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: SheccColors.dangerRed),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (ok == true && mounted) {
      try {
        await widget.api.deleteAdminUser(target['id'].toString());
        await _refresh();
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text('Deleted ${target['username']}.')),
          );
        }
      } catch (e) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Delete failed: $e')));
        }
      }
    }
  }

  Widget _eloTile(String title, dynamic elo, dynamic perf, Color accent) => Expanded(
        child: Container(
          padding: const EdgeInsets.all(10),
          decoration: BoxDecoration(
            color: SheccColors.bgPanel,
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: SheccColors.border),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title, style: const TextStyle(fontSize: 11.5, color: SheccColors.textMuted)),
              const SizedBox(height: 4),
              Text('$elo', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w900, color: accent)),
              Text('Skill Anchor: ~$perf', style: const TextStyle(fontSize: 10.5, color: SheccColors.textMuted)),
            ],
          ),
        ),
      );
}
