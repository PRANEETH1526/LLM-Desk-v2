// lib/pages/choose_count_page.dart
import 'dart:ui';
import 'package:flutter/material.dart';
import 'choose_api_mode_page.dart';

class ChooseCountPage extends StatefulWidget {
  const ChooseCountPage({super.key});

  @override
  State<ChooseCountPage> createState() => _ChooseCountPageState();
}

class _ChooseCountPageState extends State<ChooseCountPage> {
  int _selectedCount = 2;
  bool _modalShown = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_modalShown) {
        _modalShown = true;
        _showChooseCountDialog();
      }
    });
  }

  Future<void> _showChooseCountDialog() async {
    if (!mounted) return;

    final result = await showDialog<int>(
      context: context,
      barrierDismissible: false,
      builder: (dialogContext) {
        int localCount = _selectedCount;

        return Dialog(
          backgroundColor: Colors.transparent,
          insetPadding: const EdgeInsets.symmetric(horizontal: 24),
          child: ClipRRect(
            borderRadius: BorderRadius.circular(24),
            child: BackdropFilter(
              filter: ImageFilter.blur(sigmaX: 15, sigmaY: 15),
              child: Container(
                padding: const EdgeInsets.all(24),
                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: 0.18),
                  borderRadius: BorderRadius.circular(24),
                  border: Border.all(
                    color: Colors.white.withValues(alpha: 0.3),
                    width: 1.2,
                  ),
                ),
                child: StatefulBuilder(
                  builder: (context, setStateSB) {
                    return Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Text(
                          "Choose how many council members",
                          textAlign: TextAlign.center,
                          style: TextStyle(
                            fontSize: 22,
                            fontWeight: FontWeight.w700,
                            color: Colors.white,
                          ),
                        ),
                        const SizedBox(height: 16),
                        Container(
                          padding: const EdgeInsets.symmetric(horizontal: 16),
                          decoration: BoxDecoration(
                            color: Colors.white.withValues(alpha: 0.18),
                            borderRadius: BorderRadius.circular(16),
                          ),
                          child: DropdownButton<int>(
                            value: localCount,
                            isExpanded: true,
                            dropdownColor: Colors.black87,
                            underline: const SizedBox(),
                            icon: const Icon(Icons.arrow_drop_down, color: Colors.white),
                            style: const TextStyle(color: Colors.white),
                            items: [2, 3, 4].map(
                                  (e) => DropdownMenuItem<int>(
                                value: e,
                                child: Text(
                                  e.toString(),
                                  style: const TextStyle(color: Colors.white),
                                ),
                              ),
                            ).toList(),
                            onChanged: (v) {
                              if (v != null) setStateSB(() => localCount = v);
                            },
                          ),
                        ),
                        const SizedBox(height: 20),
                        ElevatedButton(
                          onPressed: () {
                            Navigator.of(dialogContext).pop(localCount);
                          },
                          child: const Text("OK"),
                        ),
                      ],
                    );
                  },
                ),
              ),
            ),
          ),
        );
      },
    );

    if (!mounted) return;

    if (result != null) {
      setState(() => _selectedCount = result);
      Navigator.of(context).push(
        MaterialPageRoute(
          builder: (_) => ChooseApiModePage(count: _selectedCount),
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.transparent,
      appBar: AppBar(
        title: const Text("LLM Desk"),
        actions: [
          IconButton(
            tooltip: "Choose council size",
            icon: const Icon(Icons.group_add, color: Colors.white),
            onPressed: _showChooseCountDialog,
          ),
        ],
      ),
      body: const Center(
        child: Icon(Icons.handshake, size: 90, color: Colors.white),
      ),
    );
  }
}