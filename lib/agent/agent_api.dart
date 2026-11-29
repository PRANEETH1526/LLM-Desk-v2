/// Thin client for THIS repo's coding-agent backend (`backend/`).
///
/// Speaks the backend protocol: JWT auth, BYOK credentials, sessions, streamed
/// messages, and approval-gated diffs.
library;

import 'dart:convert';
import 'dart:typed_data';

import 'package:http/http.dart' as http;
import 'package:mime/mime.dart';

import 'sse_client.dart';
import 'sse_common.dart';

class AgentApiException implements Exception {
  final int? status;
  final String message;
  AgentApiException(this.message, {this.status});
  @override
  String toString() => message;
}

/// A proposed file change awaiting approval.
class DiffEntry {
  final String id;
  final String filePath;
  final String? before;
  final String? after;
  final bool applied;
  DiffEntry.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        filePath = j['file_path'] as String,
        before = j['before'] as String?,
        after = j['after'] as String?,
        applied = j['applied'] as bool? ?? false;
}

/// Metadata about a stored BYOK credential. The secret itself is never returned
/// by the backend — only a 4-char hint.
class CredentialInfo {
  final String id;
  final String kind; // 'llm_provider' | 'git_host'
  final String providerName; // 'openai' | 'anthropic' | 'github' | …
  final String label;
  final String hint; // e.g. '…1234'
  CredentialInfo.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        kind = j['kind'] as String,
        providerName = j['provider_name'] as String,
        label = (j['label'] as String?) ?? 'default',
        hint = (j['hint'] as String?) ?? '';
}

/// Summary of a connected Model Provider (returned by /providers).
class ProviderConnectionInfo {
  final String id;
  final String provider;
  String get providerId => provider;
  final String name;
  final String status;
  final String hint;
  final String? baseUrl;
  final List<String> models;
  final String? createdAt;

  ProviderConnectionInfo.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String? ?? '',
        provider = j['provider'] as String? ?? '',
        name = j['name'] as String? ?? '',
        status = j['status'] as String? ?? 'connected',
        hint = j['hint'] as String? ?? '',
        baseUrl = j['base_url'] as String?,
        models = (j['models'] as List<dynamic>?)
                ?.map((e) => e.toString())
                .toList() ??
            [],
        createdAt = j['created_at'] as String?;
}

/// Result of auto-detecting a provider from an API key or base URL.
class ProviderDetectResult {
  final bool detected;
  final String? providerId;
  final String? name;
  final List<String> models;
  final String? baseUrl;
  final bool requiresCustomConfig;
  final List<String> suggestedCandidates;

  ProviderDetectResult.fromJson(Map<String, dynamic> j)
      : detected = j['detected'] as bool? ?? false,
        providerId = j['provider_id'] as String?,
        name = j['name'] as String?,
        models = (j['models'] as List<dynamic>?)
                ?.map((e) => e.toString())
                .toList() ??
            [],
        baseUrl = j['base_url'] as String?,
        requiresCustomConfig = j['requires_custom_config'] as bool? ?? false,
        suggestedCandidates = (j['suggested_candidates'] as List<dynamic>?)
                ?.map((e) => e.toString())
                .toList() ??
            [];
}

/// A catalog template / shortcut for adding a provider.
class ProviderCatalogItem {
  final String providerId;
  final String displayName;
  final String icon;
  final String? defaultBaseUrl;
  final String keyPlaceholder;
  final String description;
  final bool isCustom;

  ProviderCatalogItem.fromJson(Map<String, dynamic> j)
      : providerId = j['provider_id'] as String? ?? '',
        displayName = j['display_name'] as String? ?? '',
        icon = j['icon'] as String? ?? 'bolt',
        defaultBaseUrl = j['default_base_url'] as String?,
        keyPlaceholder = j['key_placeholder'] as String? ?? 'Paste API key',
        description = j['description'] as String? ?? '',
        isCustom = j['is_custom'] as bool? ?? false;
}

/// Summary of a past session, for the History tab.
class SessionSummary {
  final String id;
  final String repoFullName;
  final String branch;
  final String modelProvider;
  final String modelName;
  final String status;
  final String createdAt;
  SessionSummary.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        repoFullName = j['repo_full_name'] as String? ?? '',
        branch = j['branch'] as String? ?? '',
        modelProvider = j['model_provider'] as String? ?? '',
        modelName = j['model_name'] as String? ?? '',
        status = j['status'] as String? ?? '',
        createdAt = j['created_at'] as String? ?? '';
}

/// A persisted plain-chat thread, for the History tab.
class ChatThreadInfo {
  final String id;
  final String title;
  final String modelProvider;
  final String modelName;
  final String updatedAt;
  ChatThreadInfo.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        title = j['title'] as String? ?? 'Chat',
        modelProvider = j['model_provider'] as String? ?? '',
        modelName = j['model_name'] as String? ?? '',
        updatedAt = j['updated_at'] as String? ?? '';
}

class AgentApi {
  String baseUrl;
  String? token;
  String? email;

  AgentApi(this.baseUrl);

  Map<String, String> get _headers => {
        'Content-Type': 'application/json',
        if (token != null) 'Authorization': 'Bearer $token',
      };

  Uri _u(String path) => Uri.parse('$baseUrl$path');

  Map<String, dynamic> _decode(http.Response r) {
    dynamic body;
    try {
      body = r.body.isEmpty ? {} : jsonDecode(r.body);
    } catch (_) {
      body = {'detail': r.body};
    }
    if (r.statusCode >= 400) {
      final detail = body is Map ? body['detail'] : body;
      throw AgentApiException('${detail ?? 'Request failed'}',
          status: r.statusCode);
    }
    return body is Map<String, dynamic> ? body : {'value': body};
  }

  // --- Auth ---
  Future<void> register(String email, String password) async {
    final r = await http.post(_u('/auth/register'),
        headers: _headers,
        body: jsonEncode({'email': email, 'password': password}));
    token = _requireToken(_decode(r));
    this.email = email;
  }

  Future<void> login(String email, String password) async {
    final r = await http.post(_u('/auth/login'),
        headers: _headers,
        body: jsonEncode({'email': email, 'password': password}));
    token = _requireToken(_decode(r));
    this.email = email;
  }

  /// Pull the access token from an auth response, failing with a clear message
  /// rather than an opaque cast error when the server returns an unexpected body.
  String _requireToken(Map<String, dynamic> body) {
    final t = body['access_token'];
    if (t is String && t.isNotEmpty) return t;
    throw AgentApiException('Auth response did not include an access token');
  }

  /// Clear the session (used by "Log out" in the Accounts tab).
  void logout() {
    token = null;
    email = null;
  }

  // --- BYOK credentials ---
  Future<void> addCredential({
    required String kind, // 'llm_provider' | 'git_host'
    required String providerName, // 'openai' | 'anthropic' | 'github'
    required String secret,
    String label = 'default',
  }) async {
    final r = await http.post(_u('/credentials'),
        headers: _headers,
        body: jsonEncode({
          'kind': kind,
          'provider_name': providerName,
          'secret': secret,
          'label': label,
        }));
    _decode(r);
  }

  /// List stored BYOK credentials (metadata + hint only; secrets never leave the
  /// server).
  Future<List<CredentialInfo>> listCredentials() async {
    final r = await http.get(_u('/credentials'), headers: _headers);
    if (r.statusCode >= 400) _decode(r);
    final list = jsonDecode(r.body) as List;
    return list
        .map((e) => CredentialInfo.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<void> deleteCredential(String id) async {
    final r = await http.delete(_u('/credentials/$id'), headers: _headers);
    if (r.statusCode >= 400) _decode(r);
  }

  // --- Dynamic Model Providers ---
  /// Fetch provider catalog items/shortcuts for the Add Provider bottom sheet.
  Future<List<ProviderCatalogItem>> getProviderCatalog() async {
    final r = await http.get(_u('/providers/catalog'), headers: _headers);
    if (r.statusCode >= 400) _decode(r);
    final list = jsonDecode(r.body) as List;
    return list
        .map((e) => ProviderCatalogItem.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// Auto-detect provider from an API key or base URL.
  Future<ProviderDetectResult> detectProvider(String apiKey, {String? baseUrl}) async {
    final r = await http.post(
      _u('/providers/detect'),
      headers: _headers,
      body: jsonEncode({
        'api_key': apiKey,
        if (baseUrl != null && baseUrl.trim().isNotEmpty) 'base_url': baseUrl.trim(),
      }),
    );
    final j = _decode(r);
    return ProviderDetectResult.fromJson(j);
  }

  /// Connect a new model provider.
  Future<ProviderConnectionInfo> connectProvider({
    required String providerId,
    required String apiKey,
    String? baseUrl,
    String? name,
    String? label,
  }) async {
    final r = await http.post(
      _u('/providers/connect'),
      headers: _headers,
      body: jsonEncode({
        'provider_id': providerId,
        'api_key': apiKey,
        if (baseUrl != null && baseUrl.trim().isNotEmpty) 'base_url': baseUrl.trim(),
        if (name != null && name.trim().isNotEmpty) 'name': name.trim(),
        if (label != null && label.trim().isNotEmpty) 'label': label.trim(),
      }),
    );
    final j = _decode(r);
    return ProviderConnectionInfo.fromJson(j);
  }

  /// List connected model providers with status, hint, and models.
  Future<List<ProviderConnectionInfo>> listConnectedProviders() async {
    final r = await http.get(_u('/providers'), headers: _headers);
    if (r.statusCode >= 400) _decode(r);
    final list = jsonDecode(r.body) as List;
    return list
        .map((e) => ProviderConnectionInfo.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// Fetch live models for a connected provider.
  Future<List<String>> getProviderModels(String credentialId) async {
    final r = await http.get(_u('/providers/$credentialId/models'), headers: _headers);
    if (r.statusCode >= 400) _decode(r);
    final list = jsonDecode(r.body) as List;
    return list.map((e) => e.toString()).toList();
  }

  /// Delete a provider connection.
  Future<void> deleteProviderConnection(String credentialId) async {
    final r = await http.delete(_u('/providers/$credentialId'), headers: _headers);
    if (r.statusCode >= 400) _decode(r);
  }

  // --- Plain chat (ChatGPT/Gemini-style tab) ---
  /// Send one new user turn. The server loads prior history from [threadId] (or
  /// creates a new thread) and persists the exchange, so it appears in History.
  /// Returns the assistant reply and the thread id.
  Future<({String content, String threadId})> chat(
    String message, {
    String? threadId,
    String? provider,
    String? model,
  }) async {
    final r = await http.post(_u('/chat'),
        headers: _headers,
        body: jsonEncode({
          'message': message,
          if (threadId != null) 'thread_id': threadId,
          if (provider != null) 'provider': provider,
          if (model != null) 'model': model,
        }));
    final j = _decode(r);
    return (
      content: j['content'] as String? ?? '',
      threadId: j['thread_id'] as String? ?? '',
    );
  }

  /// List persisted chat threads, newest first (for the History tab).
  Future<List<ChatThreadInfo>> listThreads() async {
    final r = await http.get(_u('/chat/threads'), headers: _headers);
    if (r.statusCode >= 400) _decode(r);
    final list = jsonDecode(r.body) as List;
    return list
        .map((e) => ChatThreadInfo.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// Fetch a thread's full message list (to reopen it from History).
  Future<({String title, List<Map<String, String>> messages})> getThread(
      String id) async {
    final r = await http.get(_u('/chat/threads/$id'), headers: _headers);
    final j = _decode(r);
    final msgs = (j['messages'] as List? ?? [])
        .map((e) => {
              'role': (e['role'] as String?) ?? 'user',
              'content': (e['content'] as String?) ?? '',
            })
        .toList();
    return (title: (j['title'] as String?) ?? 'Chat', messages: msgs);
  }

  // --- Sessions ---
  /// List this user's sessions, newest first (for the History tab).
  Future<List<SessionSummary>> listSessions() async {
    final r = await http.get(_u('/sessions'), headers: _headers);
    if (r.statusCode >= 400) _decode(r);
    final list = jsonDecode(r.body) as List;
    return list
        .map((e) => SessionSummary.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<String> createSession({
    required String repoFullName,
    required String branch,
    required String modelProvider,
    required String modelName,
  }) async {
    final r = await http.post(_u('/sessions'),
        headers: _headers,
        body: jsonEncode({
          'repo_full_name': repoFullName,
          'branch': branch,
          'model_provider': modelProvider,
          'model_name': modelName,
        }));
    return _decode(r)['id'] as String;
  }

  // --- Attachments ---
  /// Largest upload the backend's direct-upload endpoint accepts (25 MB). We
  /// check client-side so a too-large pick fails immediately with a clear
  /// message instead of after a long upload.
  static const maxAttachmentBytes = 25 * 1024 * 1024;

  /// Upload one attachment and return its id, ready to pass to [postMessage].
  ///
  /// Three steps, matching the backend flow: create the record, PUT the bytes
  /// to the target it hands back, then mark it complete. The target is either a
  /// pre-signed object-storage URL (production) or this backend's own blob
  /// endpoint (local dev) — `direct` says which, and only the latter takes our
  /// Authorization header: a pre-signed URL carries its own credentials in the
  /// query string and S3 rejects a request that also presents an Authorization
  /// header. The Content-Type must match the one the backend signed.
  Future<String> uploadAttachment({
    required String filename,
    required Uint8List bytes,
    String? mimeType,
  }) async {
    if (bytes.lengthInBytes > maxAttachmentBytes) {
      final mb = (bytes.lengthInBytes / (1024 * 1024)).toStringAsFixed(1);
      throw AgentApiException('$filename is ${mb}MB; the limit is 25MB');
    }
    final mt = mimeType ??
        lookupMimeType(filename) ??
        'application/octet-stream';

    final created = _decode(await http.post(
      _u('/attachments'),
      headers: _headers,
      body: jsonEncode({
        'filename': filename,
        'mime_type': mt,
        // Images are inlined for the model as multimodal input; everything else
        // is carried as a plain file.
        'kind': mt.startsWith('image/') ? 'image' : 'file',
      }),
    ));
    final id = created['id'] as String;
    final uploadUrl = created['upload_url'] as String;
    final direct = created['direct'] as bool? ?? false;

    final put = await http.put(
      direct ? Uri.parse(uploadUrl) : _u(uploadUrl),
      headers: {
        'Content-Type': mt,
        if (!direct && token != null) 'Authorization': 'Bearer $token',
      },
      body: bytes,
    );
    if (put.statusCode >= 400) {
      throw AgentApiException(
        'Upload of $filename failed (HTTP ${put.statusCode})',
        status: put.statusCode,
      );
    }

    _decode(await http.post(_u('/attachments/$id/complete'), headers: _headers));
    return id;
  }

  // --- Messages ---
  /// Posts a user message; the agent runs in the background. Returns the URL to
  /// open for the SSE event stream.
  ///
  /// [attachmentIds] are ids from [uploadAttachment]; the backend links them to
  /// this message and inlines images for the model.
  Future<String> postMessage(
    String sessionId,
    String content, {
    List<String> attachmentIds = const [],
  }) async {
    final r = await http.post(_u('/sessions/$sessionId/messages'),
        headers: _headers,
        body: jsonEncode({
          'content': content,
          if (attachmentIds.isNotEmpty) 'attachment_ids': attachmentIds,
        }));
    return _decode(r)['events_url'] as String;
  }

  /// Opens the live SSE event stream for a session. Pass [lastEventId] to
  /// reconnect after a drop: the server replays every event after that sequence
  /// and then continues live, so no output is lost.
  Stream<SseEvent> streamEvents(String sessionId, {int? lastEventId}) {
    final headers = <String, String>{
      if (token != null) 'Authorization': 'Bearer $token',
      if (lastEventId != null) 'Last-Event-ID': '$lastEventId',
    };
    return openSse('$baseUrl/sessions/$sessionId/events', headers);
  }

  // --- Diffs + approval ---
  Future<List<DiffEntry>> pendingDiffs(String sessionId) async {
    final r = await http.get(_u('/sessions/$sessionId/diffs?applied=false'),
        headers: _headers);
    if (r.statusCode >= 400) _decode(r);
    final list = jsonDecode(r.body) as List;
    return list
        .map((e) => DiffEntry.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<Map<String, dynamic>> approve(String sessionId, String message,
      {bool push = true}) async {
    final r = await http.post(_u('/sessions/$sessionId/approve'),
        headers: _headers,
        body: jsonEncode({'message': message, 'push': push}));
    return _decode(r);
  }
}
