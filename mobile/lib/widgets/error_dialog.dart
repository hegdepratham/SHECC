import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../services/api_client.dart';
import '../theme.dart';

/// Displays an error dialog with selectable text and a one-tap Copy Error button
/// so users can share exact error messages for debugging.
Future<void> showCopyableError(
  BuildContext context,
  String title,
  Object error,
) async {
  final ts = DateTime.now().toIso8601String();
  final details = 'Shecc v${SheccApiClient.appVersion}\nTime: $ts\nAction: $title\nError: $error';
  if (!context.mounted) return;
  await showDialog<void>(
    context: context,
    builder: (ctx) => AlertDialog(
      backgroundColor: SheccColors.bgCard,
      title: Row(
        children: [
          const Icon(Icons.error_outline, color: SheccColors.dangerRed, size: 22),
          const SizedBox(width: 8),
          Expanded(child: Text(title, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w800))),
        ],
      ),
      content: SingleChildScrollView(
        child: Container(
          width: double.infinity,
          padding: const EdgeInsets.all(10),
          decoration: BoxDecoration(
            color: SheccColors.bgInput,
            borderRadius: BorderRadius.circular(8),
            border: Border.all(color: SheccColors.border),
          ),
          child: SelectableText(
            details,
            style: const TextStyle(fontFamily: 'monospace', fontSize: 11.5, color: SheccColors.textPrimary),
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(ctx),
          child: const Text('Close'),
        ),
        ElevatedButton.icon(
          onPressed: () {
            Clipboard.setData(ClipboardData(text: details));
            Navigator.pop(ctx);
            ScaffoldMessenger.of(context).showSnackBar(
              const SnackBar(content: Text('Error copied — paste it to report!')),
            );
          },
          icon: const Icon(Icons.copy_rounded, size: 16),
          label: const Text('Copy Error'),
        ),
      ],
    ),
  );
}
