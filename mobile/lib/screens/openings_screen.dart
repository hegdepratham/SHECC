import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../theme.dart';
import '../widgets/error_dialog.dart';

class OpeningsScreen extends StatefulWidget {
  final SheccApiClient api;

  const OpeningsScreen({super.key, required this.api});

  @override
  State<OpeningsScreen> createState() => _OpeningsScreenState();
}

class _OpeningsScreenState extends State<OpeningsScreen> {
  List<dynamic> _openings = [];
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
      final rows = await widget.api.getMyOpenings();
      if (mounted) setState(() => _openings = rows);
    } catch (e) {
      if (mounted) {
        setState(() => _error = e.toString());
        showCopyableError(context, 'Openings Load Failed', e);
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('My Openings')),
      body: RefreshIndicator(
        onRefresh: _load,
        child: _loading
            ? const Center(child: CircularProgressIndicator())
            : _error != null
                ? ListView(
                    padding: const EdgeInsets.all(20),
                    children: [
                      Card(
                        child: Padding(
                          padding: const EdgeInsets.all(16),
                          child: Text('Could not load openings: $_error'),
                        ),
                      ),
                    ],
                  )
                : _openings.isEmpty
                    ? ListView(
                        padding: const EdgeInsets.all(20),
                        children: const [
                          Card(
                            child: Padding(
                              padding: EdgeInsets.all(16),
                              child: Text(
                                'Play a few games first — your most played opening lines and win rates will appear here automatically.',
                                style: TextStyle(color: SheccColors.textMuted),
                              ),
                            ),
                          ),
                        ],
                      )
                    : ListView.separated(
                        padding: const EdgeInsets.all(14),
                        itemCount: _openings.length,
                        separatorBuilder: (_, _) => const SizedBox(height: 6),
                        itemBuilder: (_, idx) {
                          final o = _openings[idx];
                          final color = o['color']?.toString() ?? 'white';
                          final games = (o['games'] as num?)?.toInt() ?? 1;
                          final wins = (o['wins'] as num?)?.toInt() ?? 0;
                          final draws = (o['draws'] as num?)?.toInt() ?? 0;
                          final losses = (o['losses'] as num?)?.toInt() ?? 0;
                          final wPct = o['win_pct'] ?? 0;
                          return Card(
                            child: Padding(
                              padding: const EdgeInsets.all(12),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Row(
                                    children: [
                                      Container(
                                        width: 12,
                                        height: 12,
                                        decoration: BoxDecoration(
                                          shape: BoxShape.circle,
                                          color: color == 'white'
                                              ? SheccColors.textPrimary
                                              : SheccColors.bgInput,
                                          border: Border.all(color: SheccColors.border),
                                        ),
                                      ),
                                      const SizedBox(width: 8),
                                      Expanded(
                                        child: Text(
                                          o['line']?.toString() ?? '',
                                          style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13.5),
                                        ),
                                      ),
                                      Text(
                                        '$games g · $wPct% W',
                                        style: const TextStyle(
                                          fontSize: 11.5,
                                          fontWeight: FontWeight.w700,
                                          color: SheccColors.accentBlue,
                                        ),
                                      ),
                                    ],
                                  ),
                                  const SizedBox(height: 8),
                                  ClipRRect(
                                    borderRadius: BorderRadius.circular(4),
                                    child: SizedBox(
                                      height: 8,
                                      child: Row(
                                        children: [
                                          if (wins > 0)
                                            Flexible(
                                              flex: wins,
                                              child: Container(color: SheccColors.onlineGreen),
                                            ),
                                          if (draws > 0)
                                            Flexible(
                                              flex: draws,
                                              child: Container(color: SheccColors.textMuted),
                                            ),
                                          if (losses > 0)
                                            Flexible(
                                              flex: losses,
                                              child: Container(color: SheccColors.dangerRed),
                                            ),
                                        ],
                                      ),
                                    ),
                                  ),
                                  const SizedBox(height: 4),
                                  Text(
                                    'W $wins  ·  D $draws  ·  L $losses',
                                    style: const TextStyle(fontSize: 11, color: SheccColors.textMuted),
                                  ),
                                ],
                              ),
                            ),
                          );
                        },
                      ),
      ),
    );
  }
}
