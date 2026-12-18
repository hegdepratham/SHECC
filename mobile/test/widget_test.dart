import 'package:chess/chess.dart' as ch;
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:shecc_mobile/screens/auth_screen.dart';
import 'package:shecc_mobile/screens/match_screen.dart';
import 'package:shecc_mobile/services/api_client.dart';
import 'package:shecc_mobile/theme.dart';
import 'package:shecc_mobile/widgets/chess_board.dart';

void main() {
  testWidgets('AuthScreen renders Sign In and switches to Create Account', (WidgetTester tester) async {
    final api = SheccApiClient(baseUrl: 'http://127.0.0.1:8000');
    await tester.pumpWidget(
      MaterialApp(
        theme: buildSheccTheme(),
        home: AuthScreen(api: api, onAuthenticated: () {}),
      ),
    );

    expect(find.text('Shecc'), findsOneWidget);
    expect(find.text('Sign In'), findsWidgets);

    await tester.tap(find.text('Create Account'));
    await tester.pumpAndSettle();
    expect(find.text('Create & Send OTP'), findsOneWidget);
    expect(find.text('Phone (+country code, required)'), findsOneWidget);
  });

  testWidgets('SheccChessBoard renders 64 squares and handles piece selection', (WidgetTester tester) async {
    final game = ch.Chess();
    String? movedFrom;
    String? movedTo;

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(
            width: 320,
            height: 320,
            child: SheccChessBoard(
              game: game,
              onMove: (from, to, promo) {
                movedFrom = from;
                movedTo = to;
              },
            ),
          ),
        ),
      ),
    );

    expect(find.byType(GridView), findsOneWidget);
    // Tap e2 then e4 (row 6, col 4 -> index 52, and row 4, col 4 -> index 36)
    final squares = find.descendant(of: find.byType(GridView), matching: find.byType(GestureDetector));
    expect(squares, findsNWidgets(64));

    await tester.tap(squares.at(52));
    await tester.pump();
    await tester.tap(squares.at(36));
    await tester.pump();

    expect(movedFrom, 'e2');
    expect(movedTo, 'e4');
  });

  testWidgets('MatchScreen renders Fix My Mistakes puzzle and toggles hint arrow', (WidgetTester tester) async {
    SharedPreferences.setMockInitialValues({});
    FlutterSecureStorage.setMockInitialValues({});
    final api = SheccApiClient(baseUrl: 'http://127.0.0.1:8000');
    await tester.runAsync(() async {
      await api.setToken('jwt_test_token');
      await api.loadSaved();
    });
    expect(api.token, 'jwt_test_token');

    await tester.pumpWidget(
      MaterialApp(
        theme: buildSheccTheme(),
        home: MatchScreen(
          api: api,
          mode: MatchMode.puzzle,
          title: 'Fix My Mistakes',
          currentUser: const {'id': 'u1', 'username': 'ptm', 'elo_blitz': 840},
          puzzles: const [
            {
              'id': 'p1',
              'fen': 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
              'turn': 'white',
              'phase': 'opening',
              'played_san': 'Na3',
              'best_uci': 'e2e4',
              'best_san': 'e4',
              'cp_loss': 240,
              'opponent': 'tester',
            }
          ],
        ),
      ),
    );

    expect(find.text('Fix My Mistakes'), findsOneWidget);
    expect(find.text('Hint'), findsOneWidget);
    expect(find.textContaining('Puzzle 1/1'), findsOneWidget);

    await tester.ensureVisible(find.text('Hint'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Hint'));
    await tester.pump();
    expect(find.text('Hide Hint'), findsOneWidget);
  });
}
