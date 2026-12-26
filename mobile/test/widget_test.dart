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

class _FakeSheccApiClient extends SheccApiClient {
  int analyzeCalls = 0;
  String? lastFeedbackBotId;
  String? lastFeedbackVote;
  String? lastFeedbackMoveUci;

  _FakeSheccApiClient() : super(baseUrl: 'http://127.0.0.1:8000');

  @override
  Future<Map<String, dynamic>> analyzePosition({
    required String fen,
    int depth = 8,
  }) async {
    analyzeCalls += 1;
    return {
      'eval_cp': 120.0,
      'best_uci': 'e2e4',
      'best_san': 'e4',
      'depth': depth,
    };
  }

  @override
  Future<Map<String, dynamic>> playBotMove({
    required String fen,
    required String botId,
    required int ply,
  }) async {
    return {
      'bot_id': botId,
      'uci': 'e7e5',
      'san': 'e5',
      'target_elo': 840,
      'rationale': 'You played e5 in 12 real games here',
      'eval_cp': 35.0,
    };
  }

  @override
  Future<Map<String, dynamic>> sendBotFeedback({
    required String botId,
    required String vote,
    String? fen,
    String? moveUci,
  }) async {
    lastFeedbackBotId = botId;
    lastFeedbackVote = vote;
    lastFeedbackMoveUci = moveUci;
    return {'ok': true, 'vote': vote, 'isolation_enforced': true};
  }
}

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
    expect(find.text('Remember me (keep signed in)'), findsOneWidget);
    expect(find.byTooltip('Server URL'), findsNothing);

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

  testWidgets('MatchScreen analysis mode displays live eval bar and updates on move', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1080, 2400);
    tester.view.devicePixelRatio = 2.5;
    addTearDown(tester.view.reset);

    final api = _FakeSheccApiClient();
    await tester.pumpWidget(
      MaterialApp(
        theme: buildSheccTheme(),
        home: MatchScreen(
          api: api,
          mode: MatchMode.analysis,
          title: 'Analysis Board',
          currentUser: const {'id': 'u1', 'username': 'ptm', 'elo_blitz': 840},
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Analysis Board'), findsOneWidget);
    expect(find.text('+1.2'), findsOneWidget);
    expect(find.text('Best: e4'), findsOneWidget);
    expect(api.analyzeCalls, 1);

    // Tap e2 then e4 (row 6 col 4 -> index 52, row 4 col 4 -> index 36)
    final squares = find.descendant(of: find.byType(GridView), matching: find.byType(GestureDetector));
    await tester.tap(squares.at(52));
    await tester.pump();
    await tester.tap(squares.at(36));
    await tester.pumpAndSettle();

    expect(api.analyzeCalls, 2);
    expect(find.text('Move 1 / 1'), findsOneWidget);
  });

  testWidgets('MatchScreen bot mode displays ptm rationale and sends feedback', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1080, 2400);
    tester.view.devicePixelRatio = 2.5;
    addTearDown(tester.view.reset);

    final api = _FakeSheccApiClient();
    await tester.pumpWidget(
      MaterialApp(
        theme: buildSheccTheme(),
        home: MatchScreen(
          api: api,
          mode: MatchMode.bot,
          title: 'ptm (Clone Twin)',
          botId: 'ptm_clone',
          humanColor: 'white',
          currentUser: const {'id': 'u1', 'username': 'ptm', 'role': 'admin', 'elo_blitz': 840},
        ),
      ),
    );
    await tester.pumpAndSettle();

    // Human plays e2 -> e4; fake bot responds e7 -> e5
    final squares = find.descendant(of: find.byType(GridView), matching: find.byType(GestureDetector));
    await tester.tap(squares.at(52));
    await tester.pump();
    await tester.tap(squares.at(36));
    await tester.pumpAndSettle();

    expect(find.text('You played e5 in 12 real games here'), findsOneWidget);
    expect(find.text('Move 2 / 2'), findsOneWidget);
    expect(find.text('+0.3'), findsOneWidget);

    await tester.ensureVisible(find.text('👍 Like Me'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('👍 Like Me'));
    await tester.pumpAndSettle();

    expect(api.lastFeedbackBotId, 'ptm_clone');
    expect(api.lastFeedbackVote, 'like_me');
    expect(api.lastFeedbackMoveUci, 'e7e5');
  });

  testWidgets('SheccChessBoard queues premove during opponent turn', (WidgetTester tester) async {
    final game = ch.Chess();
    game.move({'from': 'e2', 'to': 'e4'}); // Now Black to move
    String? preFrom;
    String? preTo;

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(
            width: 320,
            height: 320,
            child: SheccChessBoard(
              game: game,
              allowedColor: ch.Color.WHITE,
              onMove: (_, _, _) {},
              onPremove: (f, t) {
                preFrom = f;
                preTo = t;
              },
            ),
          ),
        ),
      ),
    );

    final squares = find.descendant(of: find.byType(GridView), matching: find.byType(GestureDetector));
    // Queue White premove d2 (index 51) -> d4 (index 35) while it is Black's turn
    await tester.tap(squares.at(51));
    await tester.pump();
    await tester.tap(squares.at(35));
    await tester.pump();

    expect(preFrom, 'd2');
    expect(preTo, 'd4');
  });
}
