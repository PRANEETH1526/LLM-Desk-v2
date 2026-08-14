import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:llm_desk/services/database_helper.dart';
import 'choose_count_page.dart';

class SettingsDrawer extends StatelessWidget {
  const SettingsDrawer({super.key});

  @override
  Widget build(BuildContext context) {
    return Drawer(
      backgroundColor: Colors.grey[900],
      child: ListView(
        padding: EdgeInsets.zero,
        children: [
          const SizedBox(height: 80),
          const Icon(Icons.settings, color: Colors.white, size: 50),
          const SizedBox(height: 20),
          const Center(
              child: Text("Settings",
                  style: TextStyle(color: Colors.white, fontSize: 24, fontWeight: FontWeight.bold)
              )
          ),
          const SizedBox(height: 40),

          // Option 1: Clear History
          ListTile(
            leading: const Icon(Icons.delete_sweep, color: Colors.white),
            title: const Text("Clear Chat History", style: TextStyle(color: Colors.white)),
            onTap: () async {
              await DatabaseHelper.instance.clearHistory();
              if (context.mounted) {
                ScaffoldMessenger.of(context).showSnackBar(
                    const SnackBar(content: Text("History Cleared!"))
                );
                Navigator.pop(context); // Close drawer
              }
            },
          ),

          const Divider(color: Colors.white24),

          // Option 2: Reset Keys (Logout)
          ListTile(
            leading: const Icon(Icons.logout, color: Colors.redAccent),
            title: const Text("Reset API Keys", style: TextStyle(color: Colors.redAccent)),
            onTap: () async {
              // 1. Delete Keys
              const storage = FlutterSecureStorage();
              await storage.deleteAll();

              // 2. Delete History (Optional, but good for privacy)
              await DatabaseHelper.instance.clearHistory();

              // 3. Go back to start
              if (context.mounted) {
                Navigator.pushAndRemoveUntil(
                  context,
                  MaterialPageRoute(builder: (_) => const ChooseCountPage()),
                      (route) => false,
                );
              }
            },
          ),
        ],
      ),
    );
  }
}