package com.pcremote

import java.math.BigInteger
import java.security.MessageDigest
import java.text.Normalizer

/** Phone half of SRP-6a: see pc/srp.py. */
class Srp(private val code: String) {
    private val a = BigInteger(1, Link.random(48))
    val public: ByteArray = pad(G.modPow(a, N))

    fun secret(salt: ByteArray, bBytes: ByteArray): ByteArray {
        val b = BigInteger(1, bBytes)
        val u = num(public, bBytes)
        if (b.mod(N).signum() == 0 || u.signum() == 0) throw java.io.IOException("bad key")
        val x = num(salt, Normalizer.normalize(code, Normalizer.Form.NFC).trim().toByteArray())
        val base = b.subtract(K.multiply(G.modPow(x, N))).mod(N)
        return sha(pad(base.modPow(a.add(u.multiply(x)), N)))
    }

    private companion object {
        val N = BigInteger(
            "ffffffffffffffffc90fdaa22168c234c4c6628b80dc1cd129024e088a67cc74020bbea63b139b22514a08798e3404dd" +
            "ef9519b3cd3a431b302b0a6df25f14374fe1356d6d51c245e485b576625e7ec6f44c42e9a637ed6b0bff5cb6f406b7ed" +
            "ee386bfb5a899fa5ae9f24117c4b1fe649286651ece45b3dc2007cb8a163bf0598da48361c55d39a69163fa8fd24cf5f" +
            "83655d23dca3ad961c62f356208552bb9ed529077096966d670c354e4abc9804f1746c08ca18217c32905e462e36ce3b" +
            "e39e772c180e86039b2783a2ec07a28fb5c55df06f4c52c9de2bcbf6955817183995497cea956ae515d2261898fa0510" +
            "15728e5a8aaac42dad33170d04507a33a85521abdf1cba64ecfb850458dbef0a8aea71575d060c7db3970f85a6e1e4c7" +
            "abf5ae8cdb0933d71e8c94e04a25619dcee3d2261ad2ee6bf12ffa06d98a0864d87602733ec86a64521f2b18177b200c" +
            "bbe117577a615d6c770988c0bad946e208e24fa074e5ab3143db5bfce0fd108e4b82d120a93ad2caffffffffffffffff", 16)
        val G: BigInteger = BigInteger.valueOf(5)
        fun sha(vararg p: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").run { p.forEach { update(it) }; digest() }
        fun num(vararg p: ByteArray) = BigInteger(1, sha(*p))
        fun pad(n: BigInteger): ByteArray = n.toByteArray().let { b -> ByteArray(384).also { o ->
            val c = minOf(384, b.size); b.copyInto(o, 384 - c, b.size - c) } }
        val K = num(pad(N), pad(G))
    }
}
