import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'choose_count_page.dart';
import 'choose_task_page.dart';

class SplashPage extends StatefulWidget {
  const SplashPage({super.key});

  @override
  State<SplashPage> createState() => _SplashPageState();
}

class _SplashPageState extends State<SplashPage> {
  final _storage = const FlutterSecureStorage();

  @override
  void initState() {
    super.initState();
    _checkLogin();
  }

  Future<void> _checkLogin() async {
    // 1. Wait a moment for the animation/branding
    await Future.delayed(const Duration(seconds: 2));

    // 2. Check if keys are already saved
    String? savedKey = await _storage.read(key: 'chairman_key');

    if (!mounted) return;

    if (savedKey != null && savedKey.isNotEmpty) {
      // Keys exist -> Go straight to Task Page
      Navigator.pushReplacement(
        context,
        MaterialPageRoute(
          builder: (_) => const ChooseTaskPage(councilMembers: [], chairman: {}),
        ),
      );
    } else {
      // No keys -> Go to Setup Page
      Navigator.pushReplacement(
        context,
        MaterialPageRoute(builder: (_) => const ChooseCountPage()),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.black, // This replaces AppBackground
      body: Center(
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            const Icon(Icons.smart_toy, size: 80, color: Colors.white),
            const SizedBox(height: 20),
            const Text(
              "LLM DESK",
              style: TextStyle(
                fontSize: 32,
                fontWeight: FontWeight.w700,
                color: Colors.white,
                letterSpacing: 2,
              ),
            ),
          ],
        ),
      ),
    );
  }
}