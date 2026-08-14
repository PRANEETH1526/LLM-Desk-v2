import 'package:sqflite/sqflite.dart';
import 'package:path/path.dart';

class DatabaseHelper {
  // Singleton pattern (only one instance of the database exists)
  static final DatabaseHelper instance = DatabaseHelper._init();
  static Database? _database;

  DatabaseHelper._init();

  Future<Database> get database async {
    if (_database != null) return _database!;
    _database = await _initDB('llm_desk_history.db');
    return _database!;
  }

  Future<Database> _initDB(String filePath) async {
    final dbPath = await getDatabasesPath();
    final path = join(dbPath, filePath);

    return await openDatabase(path, version: 1, onCreate: _createDB);
  }

  Future _createDB(Database db, int version) async {
    // Create a table to store messages
    await db.execute('''
    CREATE TABLE messages (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      role TEXT NOT NULL,
      text TEXT NOT NULL,
      timestamp TEXT NOT NULL
    )
    ''');
  }

  // Save a message
  Future<void> insertMessage(String role, String text) async {
    final db = await instance.database;
    await db.insert('messages', {
      'role': role,
      'text': text,
      'timestamp': DateTime.now().toIso8601String(),
    });
  }

  // Load all messages
  Future<List<Map<String, dynamic>>> getHistory() async {
    final db = await instance.database;
    return await db.query('messages', orderBy: 'id ASC');
  }

  // Delete all messages
  Future<void> clearHistory() async {
    final db = await instance.database;
    await db.delete('messages');
  }
}