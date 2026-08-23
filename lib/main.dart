import 'package:flutter/material.dart';

// New: minimal connectivity flow that talks to THIS repo's coding-agent backend.
import 'agent/agent_app.dart';

// Legacy "council" app (different product / different backend) is preserved,
// unchanged, under lib/pages + lib/services. To run it instead, swap the home
// below back to `const SplashPage()` (import 'pages/splash_page.dart').

void main() {
  runApp(const AgentApp());
}
