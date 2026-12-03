package com.hulikamote.hulikamote_camera

import android.content.Context
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaCodecList
import android.os.Build
import android.media.MediaExtractor
import android.media.MediaFormat
import android.net.Uri
import android.os.SystemClock

/**
 * A video from the phone's gallery played as if it were a live camera: decoded at the video's own speed (never faster), every
 * picture turned upright and handed on as JPEG, and started again from the beginning when it ends (a CCTV never "ends").
 * A phone too slow to keep up skips pictures instead of falling behind, so the speed on the laptop stays real.
 */
class VideoFeed(
    private val context: Context,
    private val uri: Uri,
    private val preset: Preset,
    private val onJpeg: (ByteArray) -> Unit,
    private val onError: (String) -> Unit,
    private val onInfo: (String) -> Unit = {},
) : Feed {
    @Volatile private var running = false
    private var worker: Thread? = null

    fun start() {
        running = true
        worker = Thread({ play() }, "video-feed").also {
            it.isDaemon = true
            it.start()
        }
    }

    override fun stop() {
        running = false
        worker?.interrupt()
        worker?.join(2000)
    }

    /**
     * Opens a decoder that accepts this video. The phone's default (hardware) decoder can refuse a video it cannot hold,
     * e.g. 4K or a high profile: it then fails with "Error 0xfffffff4" (out of memory). So every decoder on the phone that
     * knows the format is tried in turn: the ones that say they support the size first, hardware before software.
     */
    private fun openDecoder(mime: String, format: MediaFormat): MediaCodec {
        val width = format.getInteger(MediaFormat.KEY_WIDTH)
        val height = format.getInteger(MediaFormat.KEY_HEIGHT)
        val candidates = MediaCodecList(MediaCodecList.ALL_CODECS).codecInfos
            .filter { !it.isEncoder && it.supportedTypes.any { t -> t.equals(mime, ignoreCase = true) } }
            .sortedWith(compareBy(
                { info -> if (runCatching { info.getCapabilitiesForType(mime).videoCapabilities.isSizeSupported(width, height) }.getOrDefault(false)) 0 else 1 },
                { info -> if (isSoftware(info)) 1 else 0 },
            ))
        var last: Exception? = null
        for (info in candidates) {
            var decoder: MediaCodec? = null
            try {
                decoder = MediaCodec.createByCodecName(info.name)
                decoder.configure(format, null, null, 0)
                decoder.start()
                onInfo("Decoder: ${info.name}${if (isSoftware(info)) " (software)" else ""} for $mime ${width}x$height")
                return decoder
            } catch (e: Exception) {
                last = e
                onInfo("Decoder ${info.name} refused: ${e.message ?: e.javaClass.simpleName}")
                try { decoder?.release() } catch (_: Exception) {}
            }
        }
        throw IllegalStateException(
            "this phone cannot decode this video ($mime, ${width}x$height). Try a smaller video (1080p or less, H.264). " +
                (last?.message ?: ""))
    }

    private fun isSoftware(info: MediaCodecInfo): Boolean =
        if (Build.VERSION.SDK_INT >= 29) info.isSoftwareOnly
        else info.name.startsWith("OMX.google.") || info.name.startsWith("c2.android.")

    private fun play() {
        var extractor: MediaExtractor? = null
        var codec: MediaCodec? = null
        try {
            val source = MediaExtractor().apply { setDataSource(context, uri, null) }
            extractor = source
            val track = (0 until source.trackCount).firstOrNull {
                source.getTrackFormat(it).getString(MediaFormat.KEY_MIME)?.startsWith("video/") == true
            } ?: throw IllegalStateException("That file has no video.")
            source.selectTrack(track)
            val format = source.getTrackFormat(track)
            val mime = format.getString(MediaFormat.KEY_MIME)!!
            val rotation = if (format.containsKey(MediaFormat.KEY_ROTATION)) format.getInteger(MediaFormat.KEY_ROTATION) else 0

            // Decode into the codec's own buffers and read each picture with getOutputImage (YUV, ready for Jpeg.encode).
            // Decoding into an ImageReader surface was dropped: many phone decoders refuse that output (above all for
            // HD / 4K video), and the broadcast then failed with "The video could not be played".
            val minIntervalMs = 1000L / preset.fps
            var lastEncode = 0L
            format.setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Flexible)

            val decoder = openDecoder(mime, format)
            codec = decoder

            val info = MediaCodec.BufferInfo()
            var inputDone = false
            var firstPts = -1L
            var startNs = 0L
            var slowNoted = false
            var frames = 0L
            while (running) {
                if (!inputDone) {
                    val index = decoder.dequeueInputBuffer(10_000)
                    if (index >= 0) {
                        val size = source.readSampleData(decoder.getInputBuffer(index)!!, 0)
                        if (size < 0) {
                            decoder.queueInputBuffer(index, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
                            inputDone = true
                        } else {
                            decoder.queueInputBuffer(index, 0, size, source.sampleTime, 0)
                            source.advance()
                        }
                    }
                }
                val out = decoder.dequeueOutputBuffer(info, 10_000)
                if (out >= 0) {
                    if (firstPts < 0) {
                        firstPts = info.presentationTimeUs
                        startNs = System.nanoTime()
                    }
                    val waitMs = (startNs + (info.presentationTimeUs - firstPts) * 1000 - System.nanoTime()) / 1_000_000
                    if (waitMs > 0) Thread.sleep(waitMs)
                    if (waitMs < -250) {
                        // The decoder is slower than the video (e.g. 4K on a software decoder). Dropping every late picture
                        // froze the broadcast on the first one, so the clock restarts here: play at the decoder's speed.
                        if (!slowNoted) { onInfo("The phone decodes this video slower than real time: it plays slower."); slowNoted = true }
                        firstPts = info.presentationTimeUs
                        startNs = System.nanoTime()
                    }
                    val now = SystemClock.elapsedRealtime()
                    val hasPicture = info.size > 0 || (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM) == 0
                    if (hasPicture && now - lastEncode >= minIntervalMs) {      // at most preset.fps pictures a second
                        lastEncode = now
                        try {
                            val image = decoder.getOutputImage(out)
                            if (image != null) {
                                try {
                                    onJpeg(Jpeg.encode(Yuv.of(image), preset.longSide, rotation, preset.quality))
                                    if (++frames == 1L) onInfo("First picture sent (${image.width}x${image.height}, turned $rotation deg).")
                                }
                                finally { image.close() }
                            }
                        } catch (e: Exception) {
                            onError("A video picture could not be read: ${e.message ?: e.javaClass.simpleName}")
                        }
                    }
                    decoder.releaseOutputBuffer(out, false)
                    if ((info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                        onInfo("Video ended: starting again from the beginning.")
                        source.seekTo(0, MediaExtractor.SEEK_TO_CLOSEST_SYNC)
                        decoder.flush()
                        inputDone = false
                        firstPts = -1L
                    }
                }
            }
        } catch (_: InterruptedException) {
            // stop() was called
        } catch (e: Exception) {
            if (running) onError("The video could not be played: ${e.message ?: e.javaClass.simpleName}")
        } finally {
            try { codec?.stop() } catch (_: Exception) {}
            try { codec?.release() } catch (_: Exception) {}
            try { extractor?.release() } catch (_: Exception) {}
        }
    }
}
