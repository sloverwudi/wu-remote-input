package com.wu.input;

import android.Manifest;
import android.app.Activity;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.view.Gravity;
import android.content.Intent;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;

import com.google.zxing.integration.android.IntentIntegrator;
import com.google.zxing.integration.android.IntentResult;

import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/**
 * 吴老师远程输入：手机当电脑的键盘 + 麦克风。
 * 电脑端运行 wu_input_server.py（端口 18555 HTTP / 18556 语音 / 18557 发现广播）。
 * v1.5：实时识别文字回显手机；配对码鉴权。
 * v1.6：20s 心跳，电脑端托盘绿/红状态灯。
 * v1.7：按住说话时暂停手机正在播放的音乐，松开自动恢复。
 * v1.8：方向键行；陀螺仪鼠标（按住移动 / 左键 / 右键 / 滚轮）。
 * v1.9：翻转陀螺仪方向。
 * v2.0：灵敏度滑条（300~3000，记住设置）。
 * v2.1：主界面左右两页（输入 / 触控板）。
 * v2.2：去掉触控板；扫码配对（电脑端信息窗显示二维码，手机扫码自动填 IP + 配对码）。
 * v2.3：全新深色主题 UI（卡片式布局 + 渐变主按钮 + 圆角按键）。 */
public class MainActivity extends Activity {

    private static final int HTTP_PORT = 18555;
    private static final int ASR_PORT = 18556;
    private static final int UDP_PORT = 18557;

    private TextView tvStatus;
    private TextView tvSettingsStatus;
    private TextView tvLive;
    private EditText etHost;
    private EditText etToken;
    private EditText etText;
    private Button btnTalk;
    private LinearLayout panelMain;
    private ScrollView mainScroll;
    private ScrollView panelSettings;
    private SharedPreferences prefs;
    private final Handler handler = new Handler(Looper.getMainLooper());

    private volatile TalkSession talkSession;
    private String pcHost = "";
    private String token = "";

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences("wu_input", MODE_PRIVATE);
        pcHost = prefs.getString("host", "");
        token = prefs.getString("token", "");
        getWindow().setStatusBarColor(C_BG);
        getWindow().setNavigationBarColor(C_BG);
        buildUi();
        startDiscovery();
        startHeartbeat();
        requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 1);
        if (!pcHost.isEmpty()) etHost.setText(pcHost);
        if (!token.isEmpty()) etToken.setText(token);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == 2 && grantResults.length > 0
                && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            launchScan();
        } else if (requestCode == 2) {
            toast("没有相机权限，无法扫码");
        }
    }

    // ---------------- 界面 ----------------

    // ---- 深色主题 ----
    private static final int C_BG = 0xFF12131A;        // 页面底色
    private static final int C_CARD = 0xFF1D2030;      // 卡片 / 按键
    private static final int C_TEXT = 0xFFE8EAF2;      // 主文字
    private static final int C_TEXT_DIM = 0xFF8A90A3;  // 次要文字
    private static final int C_ACCENT = 0xFF5B7CFA;    // 主色（蓝紫）
    private static final int C_ACCENT_2 = 0xFF22C3E6;  // 强调色（青）
    private static final int C_GRAD_TOP = 0xFF5B7CFA;  // 渐变起点
    private static final int C_GRAD_END = 0xFF22C3E6;  // 渐变终点

    private int dp(float v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private int lighten(int c) {
        int r = Math.min(255, (c >> 16 & 0xFF) + 30);
        int g = Math.min(255, (c >> 8 & 0xFF) + 30);
        int b = Math.min(255, (c & 0xFF) + 30);
        return 0xFF000000 | (r << 16) | (g << 8) | b;
    }

    private GradientDrawable rounded(int color, float radiusDp) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(dp(radiusDp));
        return g;
    }

    private GradientDrawable accentGradient(float radiusDp) {
        GradientDrawable g = new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                new int[]{C_GRAD_TOP, C_GRAD_END});
        g.setCornerRadius(dp(radiusDp));
        return g;
    }

    /** 圆角 + 按下变亮，替代系统默认灰按钮。 */
    private StateListDrawable pressable(int color, float radiusDp) {
        StateListDrawable s = new StateListDrawable();
        s.addState(new int[]{android.R.attr.state_pressed}, rounded(lighten(color), radiusDp));
        s.addState(new int[]{}, rounded(color, radiusDp));
        return s;
    }

    private void flat(Button b, android.graphics.drawable.Drawable bg, int textColor) {
        b.setBackground(bg);
        b.setTextColor(textColor);
        b.setStateListAnimator(null);
        b.setAllCaps(false);
    }

    private void flatInput(EditText e) {
        e.setBackground(rounded(C_CARD, 14));
        e.setTextColor(C_TEXT);
        e.setHintTextColor(C_TEXT_DIM);
        e.setPadding(dp(14), dp(12), dp(14), dp(12));
    }

    private LinearLayout.LayoutParams lp(int w, int h, int marginTop) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(w, h);
        p.topMargin = dp(marginTop);
        return p;
    }

    private void buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(C_BG);
        root.setPadding(dp(18), dp(14), dp(18), dp(14));
        setContentView(root);

        // ===== 主界面：输入页（可滚动） =====
        panelMain = new LinearLayout(this);
        panelMain.setOrientation(LinearLayout.VERTICAL);
        mainScroll = new ScrollView(this);
        mainScroll.setVerticalScrollBarEnabled(true);
        mainScroll.addView(panelMain, new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        root.addView(mainScroll, new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        // 应用标题
        TextView tvTitle = new TextView(this);
        tvTitle.setText("吴老师远程输入");
        tvTitle.setTextSize(22);
        tvTitle.setTypeface(null, Typeface.BOLD);
        tvTitle.setTextColor(C_TEXT);
        panelMain.addView(tvTitle, lp(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT, 0));

        LinearLayout topRow = new LinearLayout(this);
        topRow.setOrientation(LinearLayout.HORIZONTAL);
        topRow.setGravity(Gravity.CENTER_VERTICAL);
        tvStatus = new TextView(this);
        tvStatus.setTextSize(13);
        tvStatus.setTextColor(C_TEXT_DIM);
        tvStatus.setText(pcHost.isEmpty() ? "等待发现电脑…（同一 WiFi）" : "电脑：" + pcHost);
        tvStatus.setBackground(rounded(C_CARD, 20));
        tvStatus.setPadding(dp(14), dp(7), dp(14), dp(7));
        topRow.addView(tvStatus, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        Button btnSettings = new Button(this);
        btnSettings.setText("⚙ 设置");
        btnSettings.setTextSize(13);
        flat(btnSettings, pressable(C_CARD, 20), C_TEXT);
        btnSettings.setPadding(dp(16), dp(4), dp(16), dp(4));
        btnSettings.setOnClickListener(v -> showSettings(true));
        topRow.addView(btnSettings, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        ((LinearLayout.LayoutParams) btnSettings.getLayoutParams()).setMargins(dp(8), 0, 0, 0);
        panelMain.addView(topRow, lp(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, 10));

        etText = new EditText(this);
        etText.setHint("在这里打字（手机输入法的语音键也能用）");
        etText.setTextSize(17);
        etText.setMinLines(4);
        etText.setGravity(Gravity.TOP);
        flatInput(etText);
        panelMain.addView(etText, lp(ViewGroup.LayoutParams.MATCH_PARENT, dp(150), 12));

        // 按键行：删除 / 回车 / 换行
        LinearLayout keyRow = new LinearLayout(this);
        keyRow.setOrientation(LinearLayout.HORIZONTAL);
        keyRow.setWeightSum(3f);
        Button btnDel = keyButton("⌫ 删除");
        btnDel.setOnTouchListener((v, event) -> {
            switch (event.getAction()) {
                case MotionEvent.ACTION_DOWN:
                    deleting = true;
                    vibrate(30);
                    sendKey("backspace");
                    handler.postDelayed(delRepeat, 400);
                    return true;
                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL:
                    deleting = false;
                    handler.removeCallbacks(delRepeat);
                    return true;
            }
            return false;
        });
        keyRow.addView(btnDel, keyCell());
        Button btnEnter = keyButton("↵ 回车");
        btnEnter.setOnClickListener(v -> {
            vibrate(30);
            sendKey("enter");
        });
        keyRow.addView(btnEnter, keyCell());
        Button btnNewline = keyButton("␊ 换行");
        btnNewline.setOnClickListener(v -> {
            vibrate(30);
            sendKey("newline");
        });
        keyRow.addView(btnNewline, keyCell());
        panelMain.addView(keyRow, lp(ViewGroup.LayoutParams.MATCH_PARENT, dp(52), 12));

        // 方向键行：精准移动光标修改文字
        LinearLayout arrowRow = new LinearLayout(this);
        arrowRow.setOrientation(LinearLayout.HORIZONTAL);
        arrowRow.setWeightSum(6f);
        String[][] arrowDefs = {{"⇤", "home"}, {"←", "left"}, {"↑", "up"},
                {"↓", "down"}, {"→", "right"}, {"⇥", "end"}};
        for (String[] def : arrowDefs) {
            Button b = keyButton(def[0]);
            b.setTextSize(16);
            b.setOnClickListener(v -> {
                vibrate(20);
                sendKey(def[1]);
            });
            arrowRow.addView(b, keyCell());
        }
        panelMain.addView(arrowRow, lp(ViewGroup.LayoutParams.MATCH_PARENT, dp(46), 10));

        Button btnSend = new Button(this);
        btnSend.setText("发 送 到 电 脑");
        btnSend.setTextSize(17);
        btnSend.setTypeface(null, Typeface.BOLD);
        flat(btnSend, accentGradient(16), Color.WHITE);
        btnSend.setOnClickListener(v -> {
            vibrate(40);
            sendText();
        });
        panelMain.addView(btnSend, lp(ViewGroup.LayoutParams.MATCH_PARENT, dp(54), 12));

        btnTalk = new Button(this);
        btnTalk.setText("🎤  按 住 说 话");
        btnTalk.setTextSize(19);
        btnTalk.setTypeface(null, Typeface.BOLD);
        flat(btnTalk, accentGradient(24), Color.WHITE);
        btnTalk.setOnTouchListener((v, event) -> {
            switch (event.getAction()) {
                case MotionEvent.ACTION_DOWN:
                    vibrate(40);
                    startTalk();
                    return true;
                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL:
                    vibrate(20);
                    stopTalk();
                    return true;
            }
            return false;
        });
        panelMain.addView(btnTalk, lp(ViewGroup.LayoutParams.MATCH_PARENT, dp(92), 12));

        tvLive = new TextView(this);
        tvLive.setTextSize(14);
        tvLive.setTextColor(C_ACCENT_2);
        tvLive.setMinLines(1);
        tvLive.setMaxLines(3);
        tvLive.setBackground(rounded(C_CARD, 12));
        tvLive.setPadding(dp(14), dp(8), dp(14), dp(8));
        panelMain.addView(tvLive, lp(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, 8));

        TextView tvTip = new TextView(this);
        tvTip.setTextSize(12);
        tvTip.setTextColor(C_TEXT_DIM);
        tvTip.setText("电脑上点一下要输入的窗口（保持焦点）→ 打字发送 / 按住说话 / 方向键修正。"
                + "说“换行”“回车”“删除”也可以。换 WiFi 后点设置里的“扫码配对”即可重连。");
        panelMain.addView(tvTip, lp(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, 10));

        // ===== 设置面板（二级菜单，防误触）=====
        panelSettings = new ScrollView(this);
        panelSettings.setVisibility(View.GONE);
        panelSettings.setVerticalScrollBarEnabled(true);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(dp(20), dp(24), dp(20), dp(24));
        panelSettings.addView(box, new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        TextView title = new TextView(this);
        title.setText("连接设置");
        title.setTextSize(20);
        title.setTypeface(null, Typeface.BOLD);
        title.setTextColor(C_TEXT);
        box.addView(title, lp(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT, 0));

        TextView sub = new TextView(this);
        sub.setTextSize(12);
        sub.setTextColor(C_TEXT_DIM);
        sub.setText("正常情况下会自动发现电脑，无需手动填写。手机和电脑必须连同一个 WiFi。");
        box.addView(sub, lp(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, 8));

        etHost = new EditText(this);
        etHost.setHint("电脑 IP，如 192.168.1.100");
        etHost.setTextSize(15);
        etHost.setSingleLine(true);
        flatInput(etHost);
        box.addView(etHost, lp(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, 14));

        etToken = new EditText(this);
        etToken.setHint("配对码（电脑端 pairing.txt 里查看）");
        etToken.setTextSize(15);
        etToken.setSingleLine(true);
        flatInput(etToken);
        box.addView(etToken, lp(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, 10));

        Button btnConnect = new Button(this);
        btnConnect.setText("连接测试");
        btnConnect.setTextSize(15);
        flat(btnConnect, accentGradient(16), Color.WHITE);
        btnConnect.setOnClickListener(v -> pingPc());
        box.addView(btnConnect, lp(ViewGroup.LayoutParams.MATCH_PARENT, dp(54), 14));

        Button btnScan = new Button(this);
        btnScan.setText("📷 扫码配对（扫电脑上的二维码）");
        btnScan.setTextSize(15);
        flat(btnScan, pressable(C_CARD, 16), C_TEXT);
        btnScan.setOnClickListener(v -> {
            if (checkSelfPermission(Manifest.permission.CAMERA)
                    != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(new String[]{Manifest.permission.CAMERA}, 2);
                return;
            }
            launchScan();
        });
        box.addView(btnScan, lp(ViewGroup.LayoutParams.MATCH_PARENT, dp(54), 10));

        tvSettingsStatus = new TextView(this);
        tvSettingsStatus.setTextSize(14);
        tvSettingsStatus.setTextColor(C_TEXT_DIM);
        box.addView(tvSettingsStatus, lp(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, 10));

        Button btnBack = new Button(this);
        btnBack.setText("← 返回");
        btnBack.setTextSize(15);
        flat(btnBack, pressable(C_CARD, 16), C_TEXT_DIM);
        btnBack.setOnClickListener(v -> showSettings(false));
        box.addView(btnBack, lp(ViewGroup.LayoutParams.MATCH_PARENT, dp(54), 24));

        root.addView(panelSettings, new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
    }

    private Button keyButton(String text) {
        Button b = new Button(this);
        b.setText(text);
        b.setTextSize(15);
        b.setTypeface(null, Typeface.BOLD);
        flat(b, pressable(C_CARD, 14), C_TEXT);
        return b;
    }

    private LinearLayout.LayoutParams keyCell() {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1f);
        p.setMargins(dp(3), 0, dp(3), 0);
        return p;
    }

    private void showSettings(boolean show) {
        panelSettings.setVisibility(show ? View.VISIBLE : View.GONE);
        mainScroll.setVisibility(show ? View.GONE : View.VISIBLE);
        if (show) {
            etToken.setText(token);
            tvSettingsStatus.setText("当前电脑：" + (pcHost.isEmpty() ? "未连接" : pcHost));
        }
    }

    private void setStatus(String s) {
        runOnUiThread(() -> tvStatus.setText(s));
    }

    private void toast(String s) {
        runOnUiThread(() -> Toast.makeText(this, s, Toast.LENGTH_SHORT).show());
    }

    private void vibrate(int ms) {
        try {
            Vibrator v = (Vibrator) getSystemService(VIBRATOR_SERVICE);
            if (v == null || !v.hasVibrator()) return;
            if (android.os.Build.VERSION.SDK_INT >= 26) {
                v.vibrate(VibrationEffect.createOneShot(ms, VibrationEffect.DEFAULT_AMPLITUDE));
            } else {
                v.vibrate(ms);
            }
        } catch (Exception ignored) {
        }
    }

    // ---------------- 网络工具 ----------------

    private byte[] frame(int type, byte[] data) {
        byte[] out = new byte[5 + data.length];
        out[0] = (byte) type;
        out[1] = (byte) ((data.length >> 24) & 0xFF);
        out[2] = (byte) ((data.length >> 16) & 0xFF);
        out[3] = (byte) ((data.length >> 8) & 0xFF);
        out[4] = (byte) (data.length & 0xFF);
        System.arraycopy(data, 0, out, 5, data.length);
        return out;
    }

    private byte[] readExact(DataInputStream in, int n) throws Exception {
        byte[] buf = new byte[n];
        int off = 0;
        while (off < n) {
            int r = in.read(buf, off, n - off);
            if (r < 0) throw new Exception("连接被关闭");
            off += r;
        }
        return buf;
    }

    private String readAll(InputStream in) throws Exception {
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        byte[] buf = new byte[4096];
        int r;
        while ((r = in.read(buf)) > 0) bos.write(buf, 0, r);
        return new String(bos.toByteArray(), StandardCharsets.UTF_8);
    }

    private String postJson(String path, String json) throws Exception {
        HttpURLConnection conn = (HttpURLConnection)
                new URL("http://" + pcHost + ":" + HTTP_PORT + path).openConnection();
        conn.setRequestMethod("POST");
        conn.setConnectTimeout(4000);
        conn.setReadTimeout(4000);
        conn.setDoOutput(true);
        conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
        conn.setRequestProperty("X-Token", token);
        byte[] payload = json.getBytes(StandardCharsets.UTF_8);
        conn.setFixedLengthStreamingMode(payload.length);
        try (OutputStream os = conn.getOutputStream()) {
            os.write(payload);
        }
        return readAll(conn.getInputStream());
    }

    // ---------------- 删除键长按连删 ----------------

    private volatile boolean deleting = false;
    private final Runnable delRepeat = new Runnable() {
        @Override
        public void run() {
            if (deleting) {
                sendKey("backspace");
                handler.postDelayed(this, 150);
            }
        }
    };

    // ---------------- 按键发送 ----------------

    private void sendKey(String key) {
        if (pcHost.isEmpty()) {
            if (!"backspace".equals(key)) toast("还没连上电脑");
            return;
        }
        new Thread(() -> {
            try {
                String body = postJson("/key", new JSONObject()
                        .put("key", key).put("count", 1).toString());
                JSONObject o = new JSONObject(body);
                if (!o.optBoolean("ok")) {
                    toast("按键失败：" + o.optString("error"));
                }
            } catch (Exception e) {
                toast("按键失败：" + e.getMessage());
            }
        }, "key").start();
    }

    // ---------------- 发现电脑（UDP 广播） ----------------

    private void startDiscovery() {
        Thread t = new Thread(() -> {
            try {
                DatagramSocket sock = new DatagramSocket(null);
                sock.setReuseAddress(true);
                sock.setBroadcast(true);
                sock.bind(new InetSocketAddress(UDP_PORT));
                byte[] buf = new byte[1024];
                while (!Thread.currentThread().isInterrupted()) {
                    DatagramPacket pkt = new DatagramPacket(buf, buf.length);
                    sock.receive(pkt);
                    try {
                        JSONObject o = new JSONObject(new String(pkt.getData(), 0, pkt.getLength(),
                                StandardCharsets.UTF_8));
                        if (!"wu-input".equals(o.optString("app"))) continue;
                        String ip = pkt.getAddress().getHostAddress();
                        if (!ip.equals(pcHost)) {
                            pcHost = ip;
                            runOnUiThread(() -> {
                                if (etHost.getText().toString().trim().isEmpty()
                                        || etHost.getText().toString().trim().equals(pcHost)) {
                                    etHost.setText(ip);
                                }
                            });
                            pingPc();
                        }
                    } catch (Exception ignore) {
                    }
                }
            } catch (Exception e) {
                setStatus("发现服务不可用（其他 App 可能占用端口），请在设置里手动填电脑 IP");
            }
        }, "discovery");
        t.setDaemon(true);
        t.start();
    }

    // ---------------- 心跳：每 20s 告知电脑"我在线"（托盘图标变绿） ----------------

    private void startHeartbeat() {
        final Runnable hb = new Runnable() {
            @Override
            public void run() {
                pingSilently();
                handler.postDelayed(this, 20000);
            }
        };
        handler.postDelayed(hb, 4000);
    }

    private void pingSilently() {
        final String host = pcHost;
        if (host.isEmpty()) return;
        new Thread(() -> {
            try {
                HttpURLConnection conn = (HttpURLConnection)
                        new URL("http://" + host + ":" + HTTP_PORT + "/ping").openConnection();
                conn.setRequestProperty("X-Token", token);
                conn.setConnectTimeout(4000);
                conn.setReadTimeout(4000);
                JSONObject o = new JSONObject(readAll(conn.getInputStream()));
                if (o.optBoolean("ok")) {
                    setStatus("电脑：" + o.optString("name", "") + "（" + host + "）✓");
                } else {
                    setStatus("电脑连接异常，重试中…");
                }
            } catch (Exception e) {
                setStatus("电脑连接中断，重试中…");
            }
        }, "heartbeat").start();
    }

    // ---------------- 连接测试 ----------------

    private void pingPc() {
        final String host = etHost.getText().toString().trim();
        if (host.isEmpty()) {
            toast("请先填电脑 IP");
            return;
        }
        token = etToken.getText().toString().trim();
        new Thread(() -> {
            try {
                HttpURLConnection conn = (HttpURLConnection)
                        new URL("http://" + host + ":" + HTTP_PORT + "/ping").openConnection();
                conn.setConnectTimeout(3000);
                conn.setReadTimeout(3000);
                String body = readAll(conn.getInputStream());
                JSONObject o = new JSONObject(body);
                if (o.optBoolean("ok")) {
                    pcHost = host;
                    prefs.edit().putString("host", host).putString("token", token).apply();
                    setStatus("电脑：" + o.optString("name", "") + "（" + host + "）");
                    runOnUiThread(() ->
                            tvSettingsStatus.setText("已连接 ✓ " + o.optString("name", "") + "（" + host + "）"));
                } else {
                    setStatus("连接失败：" + body);
                    runOnUiThread(() -> tvSettingsStatus.setText("连接失败：" + body));
                }
            } catch (Exception e) {
                String msg = "连不上 " + host + "：" + e.getMessage();
                setStatus(msg);
                runOnUiThread(() -> tvSettingsStatus.setText(msg));
            }
        }, "ping").start();
    }

    // ---------------- 文字发送 ----------------

    private void sendText() {
        final String text = etText.getText().toString();
        if (text.trim().isEmpty()) {
            toast("先输入点内容");
            return;
        }
        if (pcHost.isEmpty()) {
            toast("还没连上电脑");
            return;
        }
        new Thread(() -> {
            try {
                String body = postJson("/send", new JSONObject().put("text", text).toString());
                JSONObject o = new JSONObject(body);
                if (o.optBoolean("ok")) {
                    runOnUiThread(() -> etText.setText(""));
                    toast("已上屏电脑 ✓");
                } else {
                    toast("电脑返回错误：" + o.optString("error"));
                }
            } catch (Exception e) {
                toast("发送失败：" + e.getMessage());
            }
        }, "send").start();
    }

    // ---------------- 音频焦点：说话时暂停手机播放，松开恢复 ----------------

    private Object focusRequest;   // AudioFocusRequest（API 26+）
    private final AudioManager.OnAudioFocusChangeListener focusListener =
            focus -> { };

    private void holdAudioFocus() {
        try {
            AudioManager am = (AudioManager) getSystemService(AUDIO_SERVICE);
            if (am == null) return;
            if (android.os.Build.VERSION.SDK_INT >= 26) {
                AudioFocusRequest req = new AudioFocusRequest.Builder(
                        AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
                        .setAudioAttributes(new AudioAttributes.Builder()
                                .setUsage(AudioAttributes.USAGE_MEDIA)
                                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                                .build())
                        .build();
                focusRequest = req;
                am.requestAudioFocus(req);
            } else {
                am.requestAudioFocus(focusListener, AudioManager.STREAM_MUSIC,
                        AudioManager.AUDIOFOCUS_GAIN_TRANSIENT);
            }
        } catch (Exception ignored) {
        }
    }

    private void releaseAudioFocus() {
        try {
            AudioManager am = (AudioManager) getSystemService(AUDIO_SERVICE);
            if (am == null) return;
            if (android.os.Build.VERSION.SDK_INT >= 26 && focusRequest != null) {
                am.abandonAudioFocusRequest((AudioFocusRequest) focusRequest);
                focusRequest = null;
            } else {
                am.abandonAudioFocus(focusListener);
            }
        } catch (Exception ignored) {
        }
    }

    // ---------------- 扫码配对：扫电脑端信息窗里的二维码，自动填 IP + 配对码 ----------------

    private void launchScan() {
        IntentIntegrator integrator = new IntentIntegrator(this);
        integrator.setDesiredBarcodeFormats(IntentIntegrator.QR_CODE);
        integrator.setPrompt("对准电脑端“连接信息”窗口里的二维码");
        integrator.setBeepEnabled(false);
        integrator.initiateScan();
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        IntentResult r = IntentIntegrator.parseActivityResult(requestCode, resultCode, data);
        if (r != null && r.getContents() != null) applyScanResult(r.getContents());
    }

    private void applyScanResult(String content) {
        try {
            String[] p = content.split("\\|");
            if (p.length < 3 || !"WUINPUT".equals(p[0])) {
                toast("这不是本工具的配对码，请在电脑端打开“连接信息”窗口扫码");
                return;
            }
            pcHost = p[1];
            token = p[2];
            etHost.setText(pcHost);
            etToken.setText(token);
            prefs.edit().putString("host", pcHost).putString("token", token).apply();
            toast("已读取：" + pcHost + "，正在连接…");
            pingPc();
        } catch (Exception e) {
            toast("解析二维码失败：" + e.getMessage());
        }
    }

    // ---------------- 按住说话 ----------------

    private class TalkSession {
        volatile boolean speaking = true;
        volatile boolean abandoned = false;  // 被新一段语音顶替，后台静默收尾
        Socket sock;
        AudioRecord record;
    }

    private void startTalk() {
        // 允许立即重按：上一段还在收尾也直接顶上，后台自己结束
        TalkSession old = talkSession;
        if (old != null) {
            old.abandoned = true;
            old.speaking = false;
        }
        talkSession = null;
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                != PackageManager.PERMISSION_GRANTED) {
            toast("没有麦克风权限");
            return;
        }
        if (pcHost.isEmpty()) {
            toast("还没连上电脑");
            return;
        }
        runOnUiThread(() -> {
            btnTalk.setText("正在听…松开结束");
            tvLive.setText("");
        });
        holdAudioFocus();  // 申请临时音频焦点 → 音乐 App 自动暂停
        TalkSession s = new TalkSession();
        talkSession = s;
        new Thread(() -> {
            Thread reader = null;
            try {
                s.sock = new Socket(pcHost, ASR_PORT);
                s.sock.setTcpNoDelay(true);
                DataOutputStream out = new DataOutputStream(s.sock.getOutputStream());
                out.write(frame(1, new JSONObject().put("sample_rate", 16000)
                        .put("token", token).toString().getBytes(StandardCharsets.UTF_8)));
                out.flush();

                reader = new Thread(() -> readFrames(s));
                reader.start();

                int minBuf = AudioRecord.getMinBufferSize(16000, AudioFormat.CHANNEL_IN_MONO,
                        AudioFormat.ENCODING_PCM_16BIT);
                s.record = new AudioRecord(MediaRecorder.AudioSource.MIC, 16000,
                        AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT,
                        Math.max(minBuf, 32000));
                s.record.startRecording();
                byte[] buf = new byte[3200]; // 100ms
                while (s.speaking) {
                    int n = s.record.read(buf, 0, buf.length);
                    if (n > 0) {
                        out.write(frame(2, java.util.Arrays.copyOf(buf, n)));
                        out.flush();
                    }
                }
                out.write(frame(3, new byte[0]));
                out.flush();
                try {
                    reader.join(8000); // 等最终结果被 reader 处理完再收尾
                } catch (Exception ignored) {
                }
            } catch (Exception e) {
                if (!s.abandoned) toast("语音链路异常：" + e.getMessage());
            } finally {
                try {
                    if (s.record != null) {
                        s.record.stop();
                        s.record.release();
                    }
                } catch (Exception ignore) {
                }
                try {
                    if (s.sock != null) s.sock.close();
                } catch (Exception ignore) {
                }
                if (!s.abandoned) {
                    talkSession = null;
                    runOnUiThread(() -> btnTalk.setText("按 住 说 话"));
                }
                // 只有"当前这段"结束时才释放焦点；被新一段顶替的旧会话不动
                if (talkSession == null || talkSession != s) {
                    releaseAudioFocus();
                }
            }
        }, "talk").start();
    }

    /** 持续读取电脑端回传帧：live=实时识别文本；其他=最终结果。 */
    private void readFrames(TalkSession s) {
        try {
            DataInputStream in = new DataInputStream(s.sock.getInputStream());
            while (true) {
                int len = (in.readUnsignedByte() << 24) | (in.readUnsignedByte() << 16)
                        | (in.readUnsignedByte() << 8) | in.readUnsignedByte();
                if (len <= 0 || len > (1 << 20)) throw new Exception("响应长度异常");
                JSONObject o = new JSONObject(new String(readExact(in, len), StandardCharsets.UTF_8));
                if (o.has("live")) {
                    String live = o.optString("live");
                    runOnUiThread(() -> tvLive.setText(live));
                    continue;
                }
                if (!s.abandoned) {
                    if (o.optBoolean("ok")) {
                        String t = o.optString("text", "").trim();
                        if (!t.isEmpty()) toast("识别：" + t);
                    } else {
                        toast("识别失败：" + o.optString("error", "无结果"));
                    }
                }
                runOnUiThread(() -> tvLive.setText(""));
                return;
            }
        } catch (Exception e) {
            if (!s.abandoned) toast("语音链路异常：" + e.getMessage());
            runOnUiThread(() -> tvLive.setText(""));
        }
    }

    private void stopTalk() {
        TalkSession s = talkSession;
        if (s != null) s.speaking = false;
        runOnUiThread(() -> btnTalk.setText("识别中…"));
    }
}
