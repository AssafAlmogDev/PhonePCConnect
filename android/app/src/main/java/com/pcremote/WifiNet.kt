package com.pcremote

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.NetworkInterface
import java.net.Socket

/** Keeps the connection on Wi-Fi even when the phone prefers mobile data or a VPN. */
class WifiNet(ctx: Context) : Net() {
    private val cm = ctx.applicationContext.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager

    @Suppress("DEPRECATION")
    private fun wifi() = cm.allNetworks.firstOrNull {
        val c = cm.getNetworkCapabilities(it)
        c != null && c.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) && !c.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
    }

    override fun bind(s: Any) {
        runCatching {
            val n = wifi() ?: return
            when (s) {
                is Socket -> n.bindSocket(s)
                is DatagramSocket -> n.bindSocket(s)
            }
        }
    }

    override fun localIp(): String? = runCatching {
        wifi()?.let { n ->
            cm.getLinkProperties(n)?.linkAddresses?.map { it.address }?.firstOrNull { it is Inet4Address }?.let { return it.hostAddress }
        }
        // the phone itself may be the hotspot, or be wired
        NetworkInterface.getNetworkInterfaces().toList()
            .filter { it.isUp && !it.isLoopback && Regex("(wlan|ap|swlan|softap|eth|rndis|usb).*").matches(it.name) }
            .flatMap { it.inetAddresses.toList() }
            .firstOrNull { it is Inet4Address && it.isSiteLocalAddress }?.hostAddress
    }.getOrNull()
}
