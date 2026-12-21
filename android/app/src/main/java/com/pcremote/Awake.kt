package com.pcremote

import android.content.Context
import android.net.wifi.WifiManager
import android.os.Build

/**
 * Without this a phone's Wi-Fi naps between packets to save battery, which adds 50 to 200 ms to everything.
 * Only held while the PC's screen is open.
 */
@Suppress("DEPRECATION")
class Awake(ctx: Context) {
    private val wm = ctx.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
    private val locks = listOfNotNull(
        WifiManager.WIFI_MODE_FULL_HIGH_PERF,
        if (Build.VERSION.SDK_INT >= 29) WifiManager.WIFI_MODE_FULL_LOW_LATENCY else null,
    ).map { wm.createWifiLock(it, "pcremote:$it").apply { setReferenceCounted(false) } }

    fun on() = locks.forEach { runCatching { it.acquire() } }
    fun off() = locks.forEach { runCatching { if (it.isHeld) it.release() } }

    fun speed() = runCatching { wm.connectionInfo.linkSpeed }.getOrDefault(0)
    fun band() = runCatching { wm.connectionInfo.frequency }.getOrDefault(0)
    fun signal() = runCatching { wm.connectionInfo.rssi }.getOrDefault(0)
}
