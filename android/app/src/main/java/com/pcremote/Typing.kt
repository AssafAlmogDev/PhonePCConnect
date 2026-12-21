package com.pcremote

import android.annotation.SuppressLint
import android.content.Context
import android.text.Editable
import android.text.InputType
import android.text.TextWatcher
import android.view.KeyEvent
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputConnection
import android.view.inputmethod.InputConnectionWrapper
import android.view.inputmethod.InputMethodManager
import android.widget.EditText

/**
 * An invisible text box the phone's keyboard types into. Whatever changes in it is repeated on the PC, so every
 * keyboard, language, swipe typing, voice input and emoji works, not only single key presses.
 */
@SuppressLint("AppCompatCustomView", "ViewConstructor")
class Typing(ctx: Context, private val out: Out) : EditText(ctx) {
    interface Out {
        fun typed(s: String)
        fun erase(count: Int)
        fun enter()
    }

    private var sent = ""
    private var quiet = false

    init {
        inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        imeOptions = EditorInfo.IME_FLAG_NO_EXTRACT_UI or EditorInfo.IME_FLAG_NO_FULLSCREEN or EditorInfo.IME_ACTION_NONE
        alpha = 0f
        isFocusableInTouchMode = true
        importantForAutofill = IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS
        addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            override fun afterTextChanged(e: Editable) { if (!quiet) changed(e.toString()) }
        })
    }

    private fun changed(now: String) {
        val old = sent
        sent = now
        var same = old.commonPrefixWith(now).length
        if (same > 0 && old.getOrNull(same - 1)?.isHighSurrogate() == true) same--
        val gone = old.codePointCount(same, old.length)
        if (gone > 0) out.erase(gone)
        now.substring(same).split("\n").forEachIndexed { i, part ->
            if (i > 0) out.enter()
            if (part.isNotEmpty()) out.typed(part)
        }
        if (now.endsWith("\n")) post { restart() }
    }

    /** Forget what was typed: the PC's cursor is somewhere else now, so autocorrect must not reach back. */
    fun restart() {
        if (sent.isEmpty()) return
        quiet = true
        text.clear()
        quiet = false
        sent = ""
        imm().restartInput(this)
    }

    // Our box is only a copy: its cursor always stays at the end, where the PC's cursor is.
    override fun onSelectionChanged(a: Int, b: Int) {
        val n = text?.length ?: return
        if (a != n || b != n) setSelection(n)
    }

    override fun onCreateInputConnection(info: EditorInfo): InputConnection? {
        val base = super.onCreateInputConnection(info) ?: return null
        return object : InputConnectionWrapper(base, true) {
            override fun deleteSurroundingText(before: Int, after: Int): Boolean {
                if (sent.isEmpty() && before > 0) out.erase(before)
                return super.deleteSurroundingText(before, after)
            }

            override fun deleteSurroundingTextInCodePoints(before: Int, after: Int): Boolean {
                if (sent.isEmpty() && before > 0) out.erase(before)
                return super.deleteSurroundingTextInCodePoints(before, after)
            }
        }
    }

    // backspace in an empty box changes nothing here, but must on the PC
    override fun onKeyDown(code: Int, e: KeyEvent): Boolean {
        if (code == KeyEvent.KEYCODE_DEL && sent.isEmpty()) { out.erase(1); return true }
        return super.onKeyDown(code, e)
    }

    private fun imm() = context.getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager

    fun open() { requestFocus(); imm().showSoftInput(this, 0) }
    fun hide() { imm().hideSoftInputFromWindow(windowToken, 0) }
}
