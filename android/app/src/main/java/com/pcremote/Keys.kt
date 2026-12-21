package com.pcremote

import android.content.Context
import android.content.SharedPreferences
import android.util.Base64

/** This phone's identity and the keys of paired PCs, in the app's private storage (not backed up). */
class Keys(ctx: Context) {
    private val p: SharedPreferences = ctx.getSharedPreferences("keys", Context.MODE_PRIVATE)

    val phoneId: ByteArray
        get() = bytes("phone") ?: Link.random(16).also { put("phone", it) }

    fun get(pc: String) = bytes("pc:$pc")
    fun set(pc: String, key: ByteArray) = put("pc:$pc", key)
    fun forget(pc: String) = p.edit().remove("pc:$pc").apply()

    private fun bytes(k: String) = p.getString(k, null)?.let { Base64.decode(it, Base64.NO_WRAP) }
    private fun put(k: String, v: ByteArray) = p.edit().putString(k, Base64.encodeToString(v, Base64.NO_WRAP)).apply()
}
