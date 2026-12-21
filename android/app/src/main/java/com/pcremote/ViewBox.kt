package com.pcremote

/** Where the PC picture is on the phone: fitted, zoomed and moved. No Android classes. */
class ViewBox {
    private var w = 1f; private var h = 1f             // whole area
    private var free = 1f                              // height not covered by keyboard and key row
    private var pw = 16f; private var ph = 9f          // PC screen
    var zoom = 1f; private set
    var left = 0f; private set
    var top = 0f; private set

    private val fit get() = minOf(w / pw, h / ph)
    val width get() = pw * fit * zoom
    val height get() = ph * fit * zoom

    fun pc(width: Int, height: Int) {
        pw = maxOf(1, width).toFloat(); ph = maxOf(1, height).toFloat()
        clamp()
    }

    /** The size does not shrink with the keyboard: the picture keeps its scale and can be moved instead. */
    fun area(width: Int, height: Int, visible: Int) {
        val turned = width.toFloat() != w || height.toFloat() != h
        w = maxOf(1, width).toFloat(); h = maxOf(1, height).toFloat(); free = visible.coerceIn(1, maxOf(1, height)).toFloat()
        if (turned) zoom = 1f
        clamp()
    }

    fun canPan() = width > w + 1 || height > free + 1

    fun pan(dx: Float, dy: Float) { left += dx; top += dy; clamp() }

    fun zoomBy(f: Float, x: Float, y: Float) {
        val old = zoom
        zoom = (zoom * f).coerceIn(1f, 8f)
        val k = zoom / old
        left = x - (x - left) * k
        top = y - (y - top) * k
        clamp()
    }

    /** Bring a spot of the PC screen (0..1) into the visible part, e.g. the text box above the keyboard. */
    fun reveal(u: Float, v: Float) {
        val y = top + v * height
        if (y < free * 0.1f || y > free * 0.85f) top += free / 2 - y
        val x = left + u * width
        if (x < w * 0.05f || x > w * 0.95f) left += w / 2 - x
        clamp()
    }

    /** Move the zoomed picture along so that a spot (the pointer) stays comfortably in view. */
    fun follow(u: Float, v: Float) {
        val x = left + u * width; val y = top + v * height
        left += x.coerceIn(w * 0.2f, w * 0.8f) - x
        top += y.coerceIn(free * 0.2f, free * 0.8f) - y
        clamp()
    }

    val scale get() = fit * zoom

    fun toPcX(x: Float) = ((x - left) / width).coerceIn(0f, 1f)
    fun toPcY(y: Float) = ((y - top) / height).coerceIn(0f, 1f)
    fun inside(x: Float, y: Float) = x >= left && x <= left + width && y >= top && y <= top + height

    private fun clamp() {
        left = if (width <= w) (w - width) / 2 else left.coerceIn(w - width, 0f)
        top = if (height <= free) (free - height) / 2 else top.coerceIn(free - height, 0f)
    }
}
