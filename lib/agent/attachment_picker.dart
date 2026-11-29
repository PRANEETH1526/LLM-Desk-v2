/// Picking attachments off the device.
///
/// Kept apart from both the UI and [AgentApi] so the two plugins live behind one
/// seam: the UI deals in [PickedAttachment] values and tests can swap the picker
/// for a fake without touching platform channels.
library;

import 'dart:typed_data';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart' show TargetPlatform, defaultTargetPlatform;
import 'package:image_picker/image_picker.dart';
import 'package:mime/mime.dart';

/// A file chosen by the user, already read into memory.
///
/// Attachments are small by policy (the backend caps uploads at 25 MB) and the
/// bytes go straight out over HTTP, so holding them in memory avoids dealing
/// with a path that may not exist on web or may be a transient cache entry.
class PickedAttachment {
  final String filename;
  final Uint8List bytes;
  final String mimeType;

  PickedAttachment({
    required this.filename,
    required this.bytes,
    required this.mimeType,
  });

  bool get isImage => mimeType.startsWith('image/');
  int get sizeBytes => bytes.lengthInBytes;

  String get humanSize {
    if (sizeBytes < 1024) return '$sizeBytes B';
    if (sizeBytes < 1024 * 1024) {
      return '${(sizeBytes / 1024).toStringAsFixed(0)} KB';
    }
    return '${(sizeBytes / (1024 * 1024)).toStringAsFixed(1)} MB';
  }
}

/// Where an attachment comes from. The UI offers these three.
enum AttachmentSource { gallery, camera, file }

/// Thrown when picking fails for a reason worth showing the user (a denied
/// permission, or a file the platform handed back without readable bytes).
class AttachmentPickerException implements Exception {
  final String message;
  AttachmentPickerException(this.message);
  @override
  String toString() => message;
}

/// Picks attachments. Swap this out in tests via [AttachmentPicker.instance].
class AttachmentPicker {
  static AttachmentPicker instance = AttachmentPicker();

  final ImagePicker _images = ImagePicker();

  /// Recover a pick Android lost by destroying MainActivity while the camera or
  /// gallery was in the foreground — documented image_picker behaviour on
  /// low-memory devices, and otherwise a silently dropped attachment. Returns
  /// an empty list on every other platform and when there is nothing waiting.
  Future<List<PickedAttachment>> recoverLost() async {
    if (defaultTargetPlatform != TargetPlatform.android) return const [];
    final lost = await _images.retrieveLostData();
    if (lost.isEmpty) return const [];
    if (lost.exception != null) {
      throw AttachmentPickerException(
        'The attachment was lost while the app restarted: '
        '${lost.exception!.message ?? lost.exception!.code}',
      );
    }
    return _fromXFiles([
      ...?lost.files,
      // `file` repeats the single-pick case; only use it when `files` is unset.
      if (lost.files == null && lost.file != null) lost.file!,
    ]);
  }

  /// Returns the picked files, or an empty list if the user cancelled.
  Future<List<PickedAttachment>> pick(AttachmentSource source) async {
    try {
      switch (source) {
        case AttachmentSource.gallery:
          return _fromXFiles(await _images.pickMultiImage());
        case AttachmentSource.camera:
          final shot = await _images.pickImage(source: ImageSource.camera);
          return _fromXFiles(shot == null ? const [] : [shot]);
        case AttachmentSource.file:
          // file_picker 11 exposes pickFiles as a static (no `.platform`).
          final result = await FilePicker.pickFiles(
            allowMultiple: true,
            // Read into memory directly: on web there is no path at all, and on
            // mobile the returned path can be a cache entry that is cleared
            // before we get to upload it.
            withData: true,
          );
          if (result == null) return const [];
          return [
            for (final f in result.files)
              if (f.bytes != null)
                PickedAttachment(
                  filename: f.name,
                  bytes: f.bytes!,
                  mimeType: lookupMimeType(f.name) ??
                      'application/octet-stream',
                ),
          ];
      }
    } on AttachmentPickerException {
      rethrow;
    } catch (e) {
      // Denied permissions and plugin faults both surface here; the message is
      // shown to the user, so keep it readable rather than a raw exception dump.
      throw AttachmentPickerException(_explain(source, e));
    }
  }

  Future<List<PickedAttachment>> _fromXFiles(List<XFile> files) async {
    final out = <PickedAttachment>[];
    for (final f in files) {
      final bytes = await f.readAsBytes();
      out.add(PickedAttachment(
        filename: f.name,
        bytes: bytes,
        // image_picker often leaves mimeType null on Android; the filename
        // extension is the reliable fallback.
        mimeType: f.mimeType ?? lookupMimeType(f.name) ?? 'image/jpeg',
      ));
    }
    return out;
  }

  String _explain(AttachmentSource source, Object error) {
    final text = error.toString().toLowerCase();
    if (text.contains('denied') || text.contains('permission')) {
      return source == AttachmentSource.camera
          ? 'Camera access is off for this app. Enable it in Settings to take a photo.'
          : 'Photo access is off for this app. Enable it in Settings to attach images.';
    }
    if (text.contains('no_available_camera') || text.contains('camera_access')) {
      return 'No camera is available on this device.';
    }
    return 'Could not attach that: $error';
  }
}
