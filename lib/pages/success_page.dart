// lib/pages/success_page.dart
import 'dart:ui';
import 'package:flutter/material.dart';
import 'choose_task_page.dart';

class SuccessPage extends StatelessWidget {
  final List<Map<String, dynamic>> councilMembers;
  final Map<String, dynamic> chairman;

  const SuccessPage({super.key, required this.councilMembers, required this.chairman});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.transparent,
      appBar: AppBar(title: const Text("Success")),
      body: Center(
        child: ClipRRect(
          borderRadius: BorderRadius.circular(24),
          child: BackdropFilter(
            filter: ImageFilter.blur(sigmaX: 18, sigmaY: 18),
            child: Container(
              padding: const EdgeInsets.all(28),
              width: 330,
              decoration: BoxDecoration(
                color: Colors.white.withValues(alpha: 0.18),
                borderRadius: BorderRadius.circular(24),
                border: Border.all(color: Colors.white.withValues(alpha: 0.3)),
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Icon(Icons.check_circle_rounded, size: 90, color: Colors.white),
                  const SizedBox(height: 20),
                  const Text("Successful", style: TextStyle(fontSize: 30, fontWeight: FontWeight.bold, color: Colors.white)),
                  const SizedBox(height: 26),
                  ElevatedButton(
                    onPressed: () {
                      Navigator.push(
                        context,
                        MaterialPageRoute(
                          builder: (_) => ChooseTaskPage(councilMembers: councilMembers, chairman: chairman),
                        ),
                      );
                    },
                    child: const Text("Continue"),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}