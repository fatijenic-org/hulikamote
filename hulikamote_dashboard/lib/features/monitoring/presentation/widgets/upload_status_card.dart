import 'package:flutter/material.dart';

import '../../../forensic/presentation/widgets/fx.dart';

/// The moments of a "Video file…" upload.
enum UploadStage {
  sending, // the file is going to the backend (a progress bar that fills)
  preparing, // all bytes are there; the backend checks the video and loads the models (no number to show, only the time)
  converting, // the backend turns a video it cannot read well (CCTV export, phone video) into a plain .mp4 first
  done, // the video is the live source
  failed,
}

/// Where an upload is. Immutable: the screen makes a new one on every change.
class UploadStatus {
  const UploadStatus({
    required this.name,
    required this.stage,
    this.sent = 0,
    this.total = 0,
    this.bytesPerSecond = 0,
    this.waited = Duration.zero,
    this.detail = '',
    this.error = '',
    this.convertProgress,
    this.reason = '',
  });

  final String name;
  final UploadStage stage;
  final int sent;
  final int total;
  final double bytesPerSecond;

  /// preparing: how long the backend has been at it.
  final Duration waited;

  /// done: what the video is ("1920x1080 · 25 fps · 1 min 23 s").
  final String detail;

  /// failed: why, in words.
  final String error;

  /// converting: 0..1, or null when the backend cannot tell the video's length (the bar then only moves).
  final double? convertProgress;

  /// converting: why the video is converted, in words ("camera recorder format").
  final String reason;

  double get fraction => total <= 0 ? 0 : (sent / total).clamp(0.0, 1.0);

  bool get active => stage == UploadStage.sending || stage == UploadStage.preparing || stage == UploadStage.converting;

  /// The bar's value: a number while sending or converting with a known length, else null (a moving bar).
  double? get barValue => switch (stage) {
        UploadStage.sending => fraction,
        UploadStage.converting => convertProgress,
        _ => null,
      };
}

/// "310 MB", "1.2 GB", "820 KB".
String formatBytes(num bytes) {
  const kb = 1024, mb = 1024 * 1024, gb = 1024 * 1024 * 1024;
  if (bytes >= gb) return '${(bytes / gb).toStringAsFixed(1)} GB';
  if (bytes >= mb) return '${(bytes / mb).toStringAsFixed(bytes >= 100 * mb ? 0 : 1)} MB';
  if (bytes >= kb) return '${(bytes / kb).round()} KB';
  return '${bytes.round()} B';
}

/// "14 s", "1 min 5 s".
String formatSeconds(int seconds) {
  if (seconds < 60) return '$seconds s';
  return '${seconds ~/ 60} min ${seconds % 60} s';
}

/// A card above the live picture that says, in words and numbers, where a "Video file…" upload is: how much went out, how
/// fast, what the backend is doing after that, and at the end that the video is ready (or why it is not).
class UploadStatusCard extends StatelessWidget {
  const UploadStatusCard({
    super.key,
    required this.status,
    required this.playing,
    this.compact = false,
    this.onCancel,
    this.onRetry,
    this.onDismiss,
  });

  final UploadStatus status;

  /// One slim line (title, a small bar, the numbers, the buttons) for a screen that has more to show than this.
  final bool compact;

  /// The live view is running (the "ready" card then says it shows the video; else it says to press Start).
  final bool playing;
  final VoidCallback? onCancel;
  final VoidCallback? onRetry;
  final VoidCallback? onDismiss;

  @override
  Widget build(BuildContext context) {
    final s = status;
    final (IconData icon, Color color, String title) = switch (s.stage) {
      UploadStage.sending => (Icons.cloud_upload_outlined, Fx.accent, 'Uploading ${s.name}'),
      UploadStage.preparing => (Icons.hourglass_top, Fx.warning, 'Upload finished. Getting the video ready…'),
      UploadStage.converting => (Icons.autorenew, Fx.accent, 'Converting ${s.name} so it plays'),
      UploadStage.done => (Icons.check_circle, Fx.success, '${s.name} is ready'),
      UploadStage.failed => (Icons.error_outline, Fx.danger, 'Upload failed'),
    };
    if (compact) return _slim(context, s, icon, color, title);
    return FxCard(
      key: const ValueKey('upload-card'),
      padding: const EdgeInsets.symmetric(horizontal: Fx.s16, vertical: Fx.s12),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Icon(icon, size: 20, color: color),
          const SizedBox(width: Fx.s8),
          Expanded(child: Text(title, style: Fx.body(context).copyWith(fontWeight: FontWeight.w600), overflow: TextOverflow.ellipsis)),
          ..._actions(s),
        ]),
        if (s.active) ...[
          const SizedBox(height: Fx.s8),
          ClipRRect(
            borderRadius: BorderRadius.circular(4),
            child: LinearProgressIndicator(
              key: const ValueKey('upload-bar'),
              minHeight: 6,
              value: s.barValue, // preparing (or a length nobody knows): no number, so the bar only moves
              color: color,
            ),
          ),
        ],
        const SizedBox(height: 6),
        Text(_caption(s), key: const ValueKey('upload-caption'), style: Fx.caption(context)),
      ]),
    );
  }

  /// Cancel while the file goes out, Try again after a failure, Close once it is over.
  List<Widget> _actions(UploadStatus s) => [
        if (s.stage == UploadStage.sending && onCancel != null)
          TextButton(key: const ValueKey('upload-cancel'), onPressed: onCancel, child: const Text('Cancel upload')),
        if (s.stage == UploadStage.converting && onCancel != null)
          TextButton(key: const ValueKey('convert-cancel'), onPressed: onCancel, child: const Text('Stop converting')),
        if (s.stage == UploadStage.failed && onRetry != null)
          TextButton(key: const ValueKey('upload-retry'), onPressed: onRetry, child: const Text('Try again')),
        if (!s.active && onDismiss != null)
          IconButton(key: const ValueKey('upload-dismiss'), tooltip: 'Close', visualDensity: VisualDensity.compact, icon: const Icon(Icons.close, size: 18), onPressed: onDismiss),
      ];

  /// The same news on one slim line.
  Widget _slim(BuildContext context, UploadStatus s, IconData icon, Color color, String title) {
    final text = s.stage == UploadStage.preparing ? 'Checking the file and loading the models  ·  ${formatSeconds(s.waited.inSeconds)}' : _caption(s);
    return FxCard(
      key: const ValueKey('upload-card'),
      padding: const EdgeInsets.symmetric(horizontal: Fx.s12, vertical: Fx.s4),
      child: Row(children: [
        Icon(icon, size: 18, color: color),
        const SizedBox(width: Fx.s8),
        Flexible(flex: 2, child: Text(title, style: Fx.body(context).copyWith(fontWeight: FontWeight.w600), maxLines: 1, overflow: TextOverflow.ellipsis)),
        if (s.active) ...[
          const SizedBox(width: Fx.s12),
          SizedBox(
            width: 110,
            child: ClipRRect(
              borderRadius: BorderRadius.circular(3),
              child: LinearProgressIndicator(key: const ValueKey('upload-bar'), minHeight: 4, value: s.barValue, color: color),
            ),
          ),
        ],
        const SizedBox(width: Fx.s12),
        Flexible(flex: 3, child: Text(text, key: const ValueKey('upload-caption'), style: Fx.caption(context), maxLines: 1, overflow: TextOverflow.ellipsis)),
        ..._actions(s),
      ]),
    );
  }

  String _caption(UploadStatus s) {
    switch (s.stage) {
      case UploadStage.sending:
        final percent = (s.fraction * 100).floor();
        final speed = s.bytesPerSecond > 0 ? '  ·  ${formatBytes(s.bytesPerSecond)}/s' : '';
        final left = (s.bytesPerSecond > 0 && s.sent > 0) ? ((s.total - s.sent) / s.bytesPerSecond).ceil() : -1;
        final eta = left >= 0 ? '  ·  about ${formatSeconds(left)} left' : '';
        return '$percent%  ·  ${formatBytes(s.sent)} of ${formatBytes(s.total)}$speed$eta';
      case UploadStage.preparing:
        return 'The backend saves the file, checks it and loads the models. This can take up to a minute.  ·  ${formatSeconds(s.waited.inSeconds)} so far';
      case UploadStage.converting:
        final share = s.convertProgress;
        final amount = share == null ? 'working' : '${(share * 100).floor()}%';
        final why = s.reason.isEmpty ? '' : 'Reason: ${s.reason}  ·  ';
        return '$why$amount  ·  done once, kept for next time';
      case UploadStage.done:
        final next = playing ? 'Now showing in the live view.' : 'Press Start monitoring to watch it.';
        return s.detail.isEmpty ? next : '${s.detail}  ·  $next';
      case UploadStage.failed:
        return s.error;
    }
  }
}
