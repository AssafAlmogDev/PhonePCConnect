package com.pcremote

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import java.util.concurrent.LinkedBlockingDeque
import java.util.concurrent.TimeUnit

/** Plays the PC's sound: a short cushion against uneven Wi-Fi, and never a growing delay. */
class Speaker {
    private val queue = LinkedBlockingDeque<ByteArray>()
    @Volatile private var queued = 0
    @Volatile private var running = true
    private val thread = Thread({ loop() }, "speaker").also { it.start() }

    fun play(pcm: ByteArray) {
        synchronized(queue) {
            // The network stalled and sent it all at once: skip ahead instead of lagging behind the picture for good.
            if (queued > MOST) while (queued > CUSHION) queued -= queue.pollFirst()?.size ?: break
            queue.add(pcm); queued += pcm.size
        }
    }

    fun stop() { running = false; thread.interrupt() }

    private fun loop() {
        android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_AUDIO)
        var track: AudioTrack? = null
        try {
            val format = AudioFormat.Builder().setSampleRate(RATE).setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_OUT_STEREO).build()
            val least = AudioTrack.getMinBufferSize(RATE, AudioFormat.CHANNEL_OUT_STEREO, AudioFormat.ENCODING_PCM_16BIT)
            track = AudioTrack.Builder().setAudioFormat(format)
                .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MOVIE).build())
                .setBufferSizeInBytes(maxOf(least, CUSHION)).setPerformanceMode(AudioTrack.PERFORMANCE_MODE_LOW_LATENCY).build()
            track.play()
            var filling = true
            while (running) {
                if (filling) {  // start, or after a gap: collect a little first, or it crackles
                    if (queued < CUSHION && !quiet()) { Thread.sleep(5); continue }
                    filling = false
                }
                val pcm = queue.poll(60, TimeUnit.MILLISECONDS)
                if (pcm == null) { filling = true; continue }
                synchronized(queue) { queued -= pcm.size }
                track.write(pcm, 0, pcm.size)
            }
        } catch (e: InterruptedException) {
        } catch (e: Exception) {
            android.util.Log.w("PCRemote", "sound", e)
        } finally {
            runCatching { track?.pause(); track?.flush(); track?.release() }
        }
    }

    /** A short sound that ended before the cushion was full still has to be played. */
    private var seen = 0; private var since = 0L
    private fun quiet(): Boolean {
        val now = System.nanoTime()
        if (queued != seen || queued == 0) { seen = queued; since = now }
        return queued > 0 && now - since > 80_000_000
    }

    private companion object {
        const val RATE = 48000
        const val CUSHION = RATE * 4 / 1000 * 50   // 50 ms
        const val MOST = RATE * 4 / 1000 * 180     // 180 ms
    }
}
