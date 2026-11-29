// Pins the wire protocol of AgentApi.uploadAttachment against a real HTTP
// server, because the two upload targets have incompatible auth rules and the
// difference is invisible in a mocked test:
//
//   direct=false (local dev)  -> PUT to this backend, WITH our bearer token
//   direct=true  (production) -> PUT to pre-signed object storage, WITHOUT it.
//     A pre-signed URL carries its credentials in the query string; S3 rejects
//     a request that also presents an Authorization header ("Only one auth
//     mechanism allowed"). The Content-Type must also match the one the backend
//     signed, or the signature fails.
//
// Uses a loopback HttpServer rather than a mock client so the headers asserted
// here are the ones that actually go out on the socket.

import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:llm_desk/agent/agent_api.dart';

/// Records every request, and plays the backend's attachment endpoints.
class _FakeBackend {
  _FakeBackend({required this.direct});

  final bool direct;
  late HttpServer _server;
  final List<HttpRequest> _seen = [];
  final Map<String, List<int>> bodies = {};

  String get base => 'http://127.0.0.1:${_server.port}';
  List<HttpRequest> get seen => _seen;
  HttpRequest requestTo(String path) =>
      _seen.firstWhere((r) => r.uri.path == path);

  Future<void> start() async {
    _server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    _server.listen((req) async {
      final body = await _collect(req);
      _seen.add(req);
      bodies[req.uri.path] = body;

      switch ('${req.method} ${req.uri.path}') {
        case 'POST /attachments':
          // The upload target: either an absolute URL "at object storage"
          // (same server, a distinct path) or this backend's blob endpoint.
          final key = 'users/u1/att-1/screenshot.png';
          req.response
            ..statusCode = 201
            ..headers.contentType = ContentType.json
            ..write(jsonEncode({
              'id': 'att-1',
              'storage_key': key,
              'upload_url': direct
                  ? '$base/presigned/$key?X-Amz-Signature=deadbeef'
                  : '/attachments/blob/$key',
              'upload_method': 'PUT',
              'direct': direct,
            }));
        case 'POST /attachments/att-1/complete':
          req.response
            ..statusCode = 200
            ..headers.contentType = ContentType.json
            ..write(jsonEncode({
              'id': 'att-1',
              'kind': 'image',
              'mime_type': 'image/png',
              'uploaded': true,
              'created_at': '2026-01-01T00:00:00Z',
            }));
        default:
          // Both PUT targets land here.
          req.response.statusCode = 204;
      }
      await req.response.close();
    });
  }

  Future<List<int>> _collect(HttpRequest req) async {
    final chunks = <int>[];
    await req.listen(chunks.addAll).asFuture<void>();
    return chunks;
  }

  Future<void> stop() => _server.close(force: true);
}

void main() {
  final png = Uint8List.fromList([137, 80, 78, 71, 13, 10, 26, 10, 1, 2, 3]);

  test('local-dev upload PUTs to the backend and carries the bearer token',
      () async {
    final backend = _FakeBackend(direct: false);
    await backend.start();
    addTearDown(backend.stop);
    final api = AgentApi(backend.base)..token = 'tok-123';

    final id = await api.uploadAttachment(
      filename: 'screenshot.png',
      bytes: png,
      mimeType: 'image/png',
    );

    expect(id, 'att-1');
    // Create, PUT, complete — in that order.
    expect(
      backend.seen.map((r) => '${r.method} ${r.uri.path}'),
      [
        'POST /attachments',
        'PUT /attachments/blob/users/u1/att-1/screenshot.png',
        'POST /attachments/att-1/complete',
      ],
    );
    final put = backend.requestTo('/attachments/blob/users/u1/att-1/screenshot.png');
    expect(put.headers.value('authorization'), 'Bearer tok-123');
    expect(put.headers.contentType?.mimeType, 'image/png');
    expect(
      backend.bodies['/attachments/blob/users/u1/att-1/screenshot.png'],
      png,
      reason: 'the exact bytes must reach storage',
    );
  });

  test('pre-signed upload omits Authorization and keeps the signed Content-Type',
      () async {
    final backend = _FakeBackend(direct: true);
    await backend.start();
    addTearDown(backend.stop);
    final api = AgentApi(backend.base)..token = 'tok-123';

    await api.uploadAttachment(
      filename: 'screenshot.png',
      bytes: png,
      mimeType: 'image/png',
    );

    final put = backend.requestTo('/presigned/users/u1/att-1/screenshot.png');
    expect(put.method, 'PUT');
    // The whole point: no second auth mechanism alongside the signature.
    expect(put.headers.value('authorization'), isNull);
    expect(put.uri.queryParameters['X-Amz-Signature'], 'deadbeef');
    expect(put.headers.contentType?.mimeType, 'image/png');
    expect(
      backend.bodies['/presigned/users/u1/att-1/screenshot.png'],
      png,
    );
    // Completion still goes to our backend, authenticated.
    expect(
      backend.requestTo('/attachments/att-1/complete').headers.value('authorization'),
      'Bearer tok-123',
    );
  });

  test('mime type is inferred from the filename when not supplied', () async {
    final backend = _FakeBackend(direct: false);
    await backend.start();
    addTearDown(backend.stop);
    final api = AgentApi(backend.base)..token = 'tok-123';

    await api.uploadAttachment(
      filename: 'trace.log',
      bytes: Uint8List.fromList(utf8.encode('boom')),
    );

    final create = jsonDecode(utf8.decode(backend.bodies['/attachments']!))
        as Map<String, dynamic>;
    expect(create['mime_type'], 'text/plain');
    // Non-images are carried as plain files, not inlined for the model.
    expect(create['kind'], 'file');
    expect(create['filename'], 'trace.log');
  });

  test('an image filename is classified as an image attachment', () async {
    final backend = _FakeBackend(direct: false);
    await backend.start();
    addTearDown(backend.stop);
    final api = AgentApi(backend.base)..token = 'tok-123';

    await api.uploadAttachment(filename: 'shot.png', bytes: png);

    final create = jsonDecode(utf8.decode(backend.bodies['/attachments']!))
        as Map<String, dynamic>;
    expect(create['mime_type'], 'image/png');
    expect(create['kind'], 'image');
  });

  test('a file over the cap is refused before any request is made', () async {
    final backend = _FakeBackend(direct: false);
    await backend.start();
    addTearDown(backend.stop);
    final api = AgentApi(backend.base)..token = 'tok-123';

    await expectLater(
      api.uploadAttachment(
        filename: 'huge.bin',
        bytes: Uint8List(AgentApi.maxAttachmentBytes + 1),
      ),
      throwsA(isA<AgentApiException>().having(
        (e) => e.message, 'message', allOf(contains('huge.bin'), contains('25MB')))),
    );
    expect(backend.seen, isEmpty, reason: 'no bandwidth spent on a doomed upload');
  });

  test('a failed PUT surfaces and does not mark the attachment complete',
      () async {
    final backend = _RejectingBackend();
    await backend.start();
    addTearDown(backend.stop);
    final api = AgentApi(backend.base)..token = 'tok-123';

    await expectLater(
      api.uploadAttachment(filename: 'shot.png', bytes: png),
      throwsA(isA<AgentApiException>()
          .having((e) => e.status, 'status', 413)),
    );
    expect(
      backend.paths.where((p) => p.endsWith('/complete')),
      isEmpty,
      reason: 'completing an upload that failed would mark it usable',
    );
  });
}

/// Accepts the create call, then rejects the upload with 413.
class _RejectingBackend {
  late HttpServer _server;
  final List<String> paths = [];

  String get base => 'http://127.0.0.1:${_server.port}';

  Future<void> start() async {
    _server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    _server.listen((req) async {
      await req.drain<void>();
      paths.add(req.uri.path);
      if (req.method == 'POST' && req.uri.path == '/attachments') {
        req.response
          ..statusCode = 201
          ..headers.contentType = ContentType.json
          ..write(jsonEncode({
            'id': 'att-1',
            'storage_key': 'k',
            'upload_url': '/attachments/blob/k',
            'direct': false,
          }));
      } else {
        req.response.statusCode = 413; // too large
      }
      await req.response.close();
    });
  }

  Future<void> stop() => _server.close(force: true);
}
