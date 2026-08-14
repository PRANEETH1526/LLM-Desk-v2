// lib/pages/choose_task_page.dart
import 'dart:ui';
import 'package:flutter/material.dart';
import 'chat_page.dart';

class ChooseTaskPage extends StatefulWidget {
  final List<Map<String, dynamic>> councilMembers;
  final Map<String, dynamic> chairman;

  const ChooseTaskPage({
    super.key,
    required this.councilMembers,
    required this.chairman,
  });

  @override
  State<ChooseTaskPage> createState() => _ChooseTaskPageState();
}

class _ChooseTaskPageState extends State<ChooseTaskPage> {
  final TextEditingController taskController = TextEditingController();

  final List<String> quickTasks = [
    "Coding",
    "Debugging",
    "Summarization",
    "Studying",
    "Essay Writing",
    "Explaining Concepts",
  ];

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.transparent,

      appBar: AppBar(
        title: const Text("Choose Task"),
      ),

      body: Center(
        child: SingleChildScrollView(
          child: ClipRRect(
            borderRadius: BorderRadius.circular(24),
            child: BackdropFilter(
              filter: ImageFilter.blur(sigmaX: 18, sigmaY: 18),
              child: Container(
                width: double.infinity,
                margin: const EdgeInsets.all(20),
                padding: const EdgeInsets.all(28), // Increased padding inside card

                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: 0.15),
                  borderRadius: BorderRadius.circular(24),
                  border: Border.all(
                    color: Colors.white.withValues(alpha: 0.3),
                    width: 1.2,
                  ),
                ),

                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min, // Hug content
                  children: [
                    const Text(
                      "Select or enter your task:",
                      style: TextStyle(
                        fontSize: 22,
                        fontWeight: FontWeight.w700,
                        color: Colors.white,
                      ),
                    ),

                    const SizedBox(height: 20), // More space

                    // INPUT FIELD
                    TextField(
                      controller: taskController,
                      style: const TextStyle(color: Colors.white),
                      decoration: InputDecoration(
                        labelText: "Task type",
                        labelStyle: TextStyle(
                          color: Colors.white.withValues(alpha: 0.8),
                        ),
                        filled: true,
                        fillColor: Colors.white.withValues(alpha: 0.15),
                        border: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(16),
                          borderSide: BorderSide.none,
                        ),
                        contentPadding: const EdgeInsets.symmetric(horizontal: 20, vertical: 16),
                      ),
                    ),

                    const SizedBox(height: 30), // More space

                    Text(
                      "Quick choices:",
                      style: TextStyle(
                        fontSize: 18,
                        fontWeight: FontWeight.w600,
                        color: Colors.white.withValues(alpha: 0.95),
                      ),
                    ),

                    const SizedBox(height: 16), // More space

                    // QUICK PICK BUTTONS
                    Wrap(
                      spacing: 12,    // Horizontal space
                      runSpacing: 12, // Vertical space (Fixes buttons touching)
                      children: quickTasks.map((t) {
                        return GestureDetector(
                          onTap: () => setState(() => taskController.text = t),
                          child: Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 20,
                              vertical: 12,
                            ),
                            decoration: BoxDecoration(
                              color: Colors.white.withValues(alpha: 0.22),
                              borderRadius: BorderRadius.circular(14),
                              border: Border.all(
                                color: Colors.white.withValues(alpha: 0.35),
                              ),
                            ),
                            child: Text(
                              t,
                              style: const TextStyle(
                                color: Colors.white,
                                fontSize: 15,
                                fontWeight: FontWeight.w500,
                              ),
                            ),
                          ),
                        );
                      }).toList(),
                    ),

                    const SizedBox(height: 40), // Big gap before Continue

                    // CONTINUE BUTTON
                    SizedBox(
                      width: double.infinity,
                      child: ElevatedButton(
                        onPressed: () {
                          final task = taskController.text.trim();

                          if (task.isEmpty) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              const SnackBar(
                                content: Text("Please enter a task"),
                              ),
                            );
                            return;
                          }

                          Navigator.push(
                            context,
                            MaterialPageRoute(
                              builder: (_) => ChatPage(
                                task: task,
                                councilMembers: widget.councilMembers,
                                chairman: widget.chairman,
                              ),
                            ),
                          );
                        },
                        style: ElevatedButton.styleFrom(
                          padding: const EdgeInsets.symmetric(vertical: 16),
                        ),
                        child: const Text(
                          "Continue",
                          style: TextStyle(
                            fontSize: 18,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
