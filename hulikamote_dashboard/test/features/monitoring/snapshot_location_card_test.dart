import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:hulikamote_dashboard/core/services/backend_control.dart';
import 'package:hulikamote_dashboard/features/monitoring/data/camera_api.dart';
import 'package:hulikamote_dashboard/features/monitoring/presentation/widgets/snapshot_location_card.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import '../forensic/support/test_support.dart';

/// A backend that keeps the photo location like the real one: reads, checks, and sets it. Records what the card asked.
class _Backend {
  _Backend({Map<String, dynamic>? status, this.checkOk = true, this.setError}) : status = status ?? _status();

  Map<String, dynamic> status;
  final bool checkOk;
  final String? setError;
  Map<String, dynamic>? setBody;

  static Map<String, dynamic> _status({String chosen = '', String active = r'C:\backend\snapshots', Map<String, dynamic>? move, bool fallback = false}) => {
    'chosen': chosen,
    'active': active,
    'local': r'C:\backend\snapshots',
    'using_fallback': fallback,
    'fallback_reason': fallback ? 'The system cannot find the path specified' : '',
    'restart_needed': false,
    'writable_now': true,
    'problem_now': '',
    'free_gb': 1.5,
    'moving': move != null && move['state'] == 'running',
    'move': move ?? {'state': 'none'},
  };

  static Map<String, dynamic> statusWith({String chosen = '', String active = r'C:\backend\snapshots', Map<String, dynamic>? move, bool fallback = false}) =>
      _status(chosen: chosen, active: active, move: move, fallback: fallback);

  CameraApi get api => CameraApi(
    baseUrl: 'http://test',
    client: MockClient((req) async {
      final path = req.url.path;
      if (path == '/settings/snapshots' && req.method == 'GET') return http.Response(jsonEncode(status), 200);
      if (path == '/settings/snapshots/size') return http.Response(jsonEncode({'files': 1234, 'gb': 5.5, 'complete': true}), 200);
      if (path == '/settings/snapshots/check') {
        return http.Response(jsonEncode(checkOk ? {'ok': true, 'reason': '', 'free_gb': 120.0} : {'ok': false, 'reason': 'This folder cannot be used: access denied.', 'free_gb': null}), 200);
      }
      if (path == '/settings/snapshots' && req.method == 'POST') {
        if (setError != null) return http.Response(jsonEncode({'detail': setError}), 409);
        setBody = jsonDecode(req.body) as Map<String, dynamic>;
        status = {...status, 'chosen': setBody!['dir'], 'restart_needed': true};
        return http.Response(jsonEncode(status), 200);
      }
      return http.Response('{}', 404);
    }),
  );
}

void main() {
  setUpAll(loadRoboto);

  Future<void> open(WidgetTester tester, _Backend backend, {String? pick = r'D:\evidence'}) async {
    await pumpScreen(
      tester,
      SingleChildScrollView(
        child: SnapshotLocationCard(
          api: backend.api,
          control: BackendControl(client: MockClient((_) async => http.Response('{}', 200))),
          pickFolder: () async => pick,
        ),
      ),
    );
    await tester.pump(const Duration(milliseconds: 300));
  }

  testWidgets('shows where the photos go now and offers to choose another folder', (tester) async {
    await open(tester, _Backend());
    expect(find.textContaining(r'C:\backend\snapshots'), findsOneWidget);
    expect(find.byKey(const ValueKey('snapshot-choose')), findsOneWidget);
    expect(find.byKey(const ValueKey('snapshot-back')), findsNothing);      // already on this PC
    expect(find.byKey(const ValueKey('snapshot-fallback')), findsNothing);
  });

  testWidgets('a chosen folder is checked, the photos are counted, and it is kept as the default with the photos moved', (tester) async {
    final backend = _Backend();
    await open(tester, backend);
    await tester.tap(find.byKey(const ValueKey('snapshot-choose')));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text(r'D:\evidence'), findsOneWidget);
    expect(find.textContaining('1234 photos'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('snapshot-keep')));
    await tester.pump(const Duration(milliseconds: 300));
    expect(backend.setBody, {'dir': r'D:\evidence', 'move': true});
    expect(find.byKey(const ValueKey('snapshot-restart')), findsOneWidget);   // it applies after the backend restarts
    expect(find.byKey(const ValueKey('snapshot-back')), findsOneWidget);      // and the operator can go back to this PC
  });

  testWidgets('the photos already saved can be left where they are', (tester) async {
    final backend = _Backend();
    await open(tester, backend);
    await tester.tap(find.byKey(const ValueKey('snapshot-choose')));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.byKey(const ValueKey('snapshot-move')));
    await tester.pump();
    await tester.tap(find.byKey(const ValueKey('snapshot-keep')));
    await tester.pump(const Duration(milliseconds: 300));
    expect(backend.setBody, {'dir': r'D:\evidence', 'move': false});
  });

  testWidgets('a folder the backend refuses cannot be kept, and says why', (tester) async {
    await open(tester, _Backend(checkOk: false));
    await tester.tap(find.byKey(const ValueKey('snapshot-choose')));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.textContaining('access denied'), findsOneWidget);
    final keep = tester.widget<FilledButton>(find.byKey(const ValueKey('snapshot-keep')));
    expect(keep.onPressed, isNull);
  });

  testWidgets('a missing drive is explained and the photos are said to stay on this PC', (tester) async {
    final status = _Backend.statusWith(chosen: r'E:\snapshots', fallback: true);
    await open(tester, _Backend(status: status));
    expect(find.byKey(const ValueKey('snapshot-fallback')), findsOneWidget);
    expect(find.textContaining('kept on this PC'), findsOneWidget);
  });

  testWidgets('while photos are moved the progress shows and nothing can be changed', (tester) async {
    final status = _Backend.statusWith(
      chosen: r'D:\evidence',
      move: {'state': 'running', 'total': 1000, 'left': 400, 'percent': 60},
    );
    await open(tester, _Backend(status: status));
    expect(find.byKey(const ValueKey('snapshot-progress')), findsOneWidget);
    expect(find.textContaining('60 %'), findsOneWidget);
    expect(tester.widget<OutlinedButton>(find.byKey(const ValueKey('snapshot-choose'))).onPressed, isNull);
    expect(find.byKey(const ValueKey('snapshot-restart')), findsNothing);       // restarting now would stop the move
    await tester.pumpWidget(const SizedBox());                                  // leaves no timer behind
  });

  testWidgets('a move that stopped can be carried on', (tester) async {
    final status = _Backend.statusWith(move: {'state': 'stopped', 'total': 1000, 'left': 120, 'percent': 88});
    await open(tester, _Backend(status: status));
    expect(find.byKey(const ValueKey('snapshot-stopped')), findsOneWidget);
    expect(find.text('Carry on'), findsOneWidget);
  });

  testWidgets('a run in progress is told to the operator in the backend\'s own words', (tester) async {
    await open(tester, _Backend(setError: 'The Live Monitor is running. Stop it first.'));
    await tester.tap(find.byKey(const ValueKey('snapshot-choose')));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.byKey(const ValueKey('snapshot-keep')));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.textContaining('Stop it first'), findsOneWidget);
  });
}
