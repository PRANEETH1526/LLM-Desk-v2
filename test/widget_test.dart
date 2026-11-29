// Offline build smoke test: the app boots into RootGate and shows its loading
// state on the first frame, without reaching a backend. This catches build-time
// crashes in the widget tree; the backend-dependent flow is covered elsewhere.

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:llm_desk/agent/agent_app.dart';

void main() {
  testWidgets('AgentApp builds and shows its loading state', (tester) async {
    await tester.pumpWidget(const AgentApp());

    // First frame, before any async bootstrap completes: the app tree is up and
    // RootGate is showing its progress indicator.
    expect(find.byType(MaterialApp), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
  });
}
