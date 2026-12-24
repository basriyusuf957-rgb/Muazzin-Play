import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ANDROID_NS = "http://schemas.android.com/apk/res/android"
ET.register_namespace("android", ANDROID_NS)


def detect_package_and_main(src_root: Path):
    main_files = list(src_root.rglob("MainActivity.java")) + list(src_root.rglob("MainActivity.kt"))
    if not main_files:
        raise SystemExit("MainActivity not found")
    main_file = main_files[0]
    content = main_file.read_text(encoding="utf-8")
    m = re.search(r"package\s+([a-zA-Z0-9_.]+)", content)
    pkg = m.group(1) if m else "com.getcapacitor.app"
    return pkg, main_file


def write_java_files(target_dir: Path, pkg: str, main_file: Path):
    files = {
        "QiblaSensorBridge.java": """package __PKG__;

import android.content.Context;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.webkit.WebView;

public class QiblaSensorBridge implements SensorEventListener {
    private final SensorManager sensorManager;
    private final WebView webView;
    private Sensor rotationSensor;
    private boolean isListening = false;
    private long lastEmitMs = 0L;
    private float lastHeading = -999f;

    public QiblaSensorBridge(Context context, WebView webView) {
        this.sensorManager = (SensorManager) context.getSystemService(Context.SENSOR_SERVICE);
        this.webView = webView;
    }

    public void start() {
        if (isListening || sensorManager == null) return;
        rotationSensor = sensorManager.getDefaultSensor(Sensor.TYPE_ROTATION_VECTOR);
        if (rotationSensor == null) {
            rotationSensor = sensorManager.getDefaultSensor(Sensor.TYPE_GEOMAGNETIC_ROTATION_VECTOR);
        }
        if (rotationSensor != null) {
            sensorManager.registerListener(this, rotationSensor, SensorManager.SENSOR_DELAY_UI);
            isListening = true;
        }
    }

    public void stop() {
        if (!isListening || sensorManager == null) return;
        sensorManager.unregisterListener(this);
        isListening = false;
    }

    @Override
    public void onSensorChanged(SensorEvent event) {
        if (event == null) return;
        int type = event.sensor.getType();
        if (type != Sensor.TYPE_ROTATION_VECTOR && type != Sensor.TYPE_GEOMAGNETIC_ROTATION_VECTOR) return;

        long now = System.currentTimeMillis();
        if (now - lastEmitMs < 110L) return;

        float[] rotationMatrix = new float[9];
        float[] orientation = new float[3];
        SensorManager.getRotationMatrixFromVector(rotationMatrix, event.values);
        SensorManager.getOrientation(rotationMatrix, orientation);

        float azimuthDeg = ((float) Math.toDegrees(orientation[0]) % 360f + 360f) % 360f;
        if (lastHeading >= 0f && angularDiff(lastHeading, azimuthDeg) < 1.2f) return;

        lastHeading = azimuthDeg;
        lastEmitMs = now;
        final float rounded = Math.round(azimuthDeg * 10f) / 10f;

        webView.post(() -> webView.evaluateJavascript(
            "window.dispatchEvent(new CustomEvent('muazzinNativeHeading', { detail: { heading: " + rounded + ", source: 'rotation_vector' } }));",
            null
        ));
    }

    @Override
    public void onAccuracyChanged(Sensor sensor, int accuracy) {}

    private float angularDiff(float a, float b) {
        float d = ((b - a + 540f) % 360f) - 180f;
        return Math.abs(d);
    }
}
""",
        "AzanAlarmScheduler.java": """package __PKG__;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import org.json.JSONArray;
import org.json.JSONObject;
import java.util.Calendar;

public class AzanAlarmScheduler {
    public static final String PREFS = "muazzin_native_azan_prefs";
    public static final String KEY_SCHEDULE_JSON = "schedule_json";

    public static void saveAndSchedule(Context context, String jsonStr) {
        SharedPreferences sp = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        sp.edit().putString(KEY_SCHEDULE_JSON, jsonStr).apply();
        scheduleFromPrefs(context);
    }

    public static void scheduleFromPrefs(Context context) {
        SharedPreferences sp = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String jsonStr = sp.getString(KEY_SCHEDULE_JSON, null);
        if (jsonStr == null || jsonStr.isEmpty()) return;

        AlarmManager am = (AlarmManager) context.getSystemService(Context.ALARM_SERVICE);
        if (am == null) return;

        try {
            JSONArray arr = new JSONArray(jsonStr);
            long now = System.currentTimeMillis();

            for (int i = 0; i < arr.length(); i++) {
                JSONObject item = arr.getJSONObject(i);
                int id = item.optInt("id", 200 + i);
                String name = item.optString("name", "Salat");
                String timeStr = item.optString("time", "00:00");
                int mode = item.optInt("mode", 0);

                cancelAlarm(context, am, id);
                if (mode == 2) continue;

                String[] parts = timeStr.split(":");
                int hour = Integer.parseInt(parts[0]);
                int minute = Integer.parseInt(parts[1]);

                Calendar cal = Calendar.getInstance();
                cal.set(Calendar.HOUR_OF_DAY, hour);
                cal.set(Calendar.MINUTE, minute);
                cal.set(Calendar.SECOND, 0);
                cal.set(Calendar.MILLISECOND, 0);
                if (cal.getTimeInMillis() <= now) {
                    cal.add(Calendar.DAY_OF_YEAR, 1);
                }

                Intent intent = new Intent(context, AzanReceiver.class);
                intent.setAction("__PKG__.ACTION_AZAN_ALARM");
                intent.putExtra("alarm_id", id);
                intent.putExtra("prayer_name", name);
                intent.putExtra("prayer_time", timeStr);
                intent.putExtra("mode", mode);

                int flags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
                PendingIntent pi = PendingIntent.getBroadcast(context, id, intent, flags);

                scheduleWithPolicy(context, am, cal.getTimeInMillis(), pi, mode);
            }
        } catch (Exception ignored) {}
    }

    public static void scheduleTestInSeconds(Context context, int seconds) {
        AlarmManager am = (AlarmManager) context.getSystemService(Context.ALARM_SERVICE);
        if (am == null) return;

        long triggerAt = System.currentTimeMillis() + (seconds * 1000L);
        Intent intent = new Intent(context, AzanReceiver.class);
        intent.setAction("__PKG__.ACTION_AZAN_ALARM");
        intent.putExtra("alarm_id", 9901);
        intent.putExtra("prayer_name", "Uji Azan Native");
        intent.putExtra("prayer_time", "Sekarang");
        intent.putExtra("mode", 0);

        int flags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
        PendingIntent pi = PendingIntent.getBroadcast(context, 9901, intent, flags);
        scheduleWithPolicy(context, am, triggerAt, pi, 0);
    }

    private static void scheduleWithPolicy(Context context, AlarmManager am, long triggerAt, PendingIntent pi, int mode) {
        if (mode == 0) {
            Intent showIntent = new Intent(context, MainActivity.class);
            showIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
            PendingIntent showPi = PendingIntent.getActivity(
                context, 7799, showIntent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
            );
            AlarmManager.AlarmClockInfo info = new AlarmManager.AlarmClockInfo(triggerAt, showPi);
            am.setAlarmClock(info, pi);
            return;
        }

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && !am.canScheduleExactAlarms()) {
            am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerAt, pi);
        } else {
            am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerAt, pi);
        }
    }

    private static void cancelAlarm(Context context, AlarmManager am, int id) {
        Intent intent = new Intent(context, AzanReceiver.class);
        intent.setAction("__PKG__.ACTION_AZAN_ALARM");
        int flags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
        PendingIntent pi = PendingIntent.getBroadcast(context, id, intent, flags);
        am.cancel(pi);
    }
}
""",
        "AzanReceiver.java": """package __PKG__;

import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.os.VibrationEffect;
import android.os.Vibrator;
import androidx.core.app.NotificationCompat;

public class AzanReceiver extends BroadcastReceiver {
    public static final String CHANNEL_ALERT = "muazzin_native_alert_v1";

    @Override
    public void onReceive(Context context, Intent intent) {
        if (intent == null) return;
        int alarmId = intent.getIntExtra("alarm_id", 200);
        String name = intent.getStringExtra("prayer_name");
        String timeStr = intent.getStringExtra("prayer_time");
        int mode = intent.getIntExtra("mode", 0);
        if (name == null) name = "Salat";
        if (timeStr == null) timeStr = "";

        ensureChannel(context);

        NotificationCompat.Builder nb = new NotificationCompat.Builder(context, CHANNEL_ALERT)
            .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
            .setContentTitle("Waktu " + name)
            .setContentText("Telah masuk waktu salat " + name + (timeStr.isEmpty() ? "" : " (" + timeStr + ")"))
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setAutoCancel(true);

        NotificationManager nm = (NotificationManager) context.getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm != null) {
            nm.notify(alarmId, nb.build());
        }

        if (mode == 0) {
            Intent svc = new Intent(context, AzanForegroundService.class);
            svc.putExtra("prayer_name", name);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                context.startForegroundService(svc);
            } else {
                context.startService(svc);
            }
        } else if (mode == 1) {
            Vibrator vib = (Vibrator) context.getSystemService(Context.VIBRATOR_SERVICE);
            if (vib != null) {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    vib.vibrate(VibrationEffect.createWaveform(new long[]{0, 600, 300, 600, 300, 800}, -1));
                } else {
                    vib.vibrate(1200);
                }
            }
        }

        if (alarmId != 9901) {
            AzanAlarmScheduler.scheduleFromPrefs(context);
        }
    }

    private void ensureChannel(Context context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return;
        NotificationManager nm = (NotificationManager) context.getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) return;
        NotificationChannel ch = new NotificationChannel(
            CHANNEL_ALERT,
            "Alarm Waktu Salat",
            NotificationManager.IMPORTANCE_HIGH
        );
        ch.setDescription("Notifikasi alarm waktu salat native");
        ch.setLockscreenVisibility(android.app.Notification.VISIBILITY_PUBLIC);
        nm.createNotificationChannel(ch);
    }
}
""",
        "StopAzanReceiver.java": """package __PKG__;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

public class StopAzanReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        if (context == null) return;
        Intent svc = new Intent(context, AzanForegroundService.class);
        svc.setAction(AzanForegroundService.ACTION_STOP);
        context.startService(svc);
    }
}
""",
        "AzanForegroundService.java": """package __PKG__;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.media.AudioAttributes;
import android.media.MediaPlayer;
import android.net.Uri;
import android.os.Build;
import android.os.IBinder;
import androidx.core.app.NotificationCompat;

public class AzanForegroundService extends Service {
    public static final String ACTION_STOP = "__PKG__.ACTION_STOP_AZAN";
    public static final String CHANNEL_FG = "muazzin_azan_fg_v2";
    public static final int NOTIF_ID = 7701;
    private MediaPlayer player;

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            stopPlaybackAndService();
            return START_NOT_STICKY;
        }

        String prayerName = intent != null ? intent.getStringExtra("prayer_name") : "Salat";
        if (prayerName == null) prayerName = "Salat";

        Notification notif = buildNotification(prayerName);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK);
        } else {
            startForeground(NOTIF_ID, notif);
        }

        playAzan();
        return START_NOT_STICKY;
    }

    private Notification buildNotification(String prayerName) {
        ensureChannel();
        Intent openIntent = new Intent(this, MainActivity.class);
        openIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent openPi = PendingIntent.getActivity(
            this, 7700, openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );

        Intent stopIntent = new Intent(this, StopAzanReceiver.class);
        stopIntent.setAction(ACTION_STOP);
        PendingIntent stopPi = PendingIntent.getBroadcast(
            this, 7702, stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );

        return new NotificationCompat.Builder(this, CHANNEL_FG)
            .setSmallIcon(android.R.drawable.ic_media_play)
            .setContentTitle("Azan " + prayerName)
            .setContentText("Sedang memutar suara azan • Tekan STOP untuk mematikan")
            .setContentIntent(openPi)
            .setCategory(NotificationCompat.CATEGORY_TRANSPORT)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, "STOP", stopPi)
            .build();
    }

    private void playAzan() {
        stopPlayerOnly();
        try {
            int resId = getResources().getIdentifier("azan", "raw", getPackageName());
            if (resId == 0) {
                stopPlaybackAndService();
                return;
            }
            Uri uri = Uri.parse("android.resource://" + getPackageName() + "/" + resId);
            player = new MediaPlayer();
            player.setAudioAttributes(
                new AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_ALARM)
                    .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                    .build()
            );
            player.setDataSource(this, uri);
            player.setOnCompletionListener(mp -> stopPlaybackAndService());
            player.setOnErrorListener((mp, what, extra) -> {
                stopPlaybackAndService();
                return true;
            });
            player.prepare();
            player.start();
        } catch (Exception e) {
            stopPlaybackAndService();
        }
    }

    private void stopPlayerOnly() {
        if (player != null) {
            try {
                if (player.isPlaying()) player.stop();
            } catch (Exception ignored) {}
            try {
                player.release();
            } catch (Exception ignored) {}
            player = null;
        }
    }

    private void stopPlaybackAndService() {
        stopPlayerOnly();
        stopForeground(true);
        stopSelf();
    }

    private void ensureChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return;
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        if (nm == null) return;
        NotificationChannel ch = new NotificationChannel(
            CHANNEL_FG,
            "Kontrol Azan (Lockscreen)",
            NotificationManager.IMPORTANCE_DEFAULT
        );
        ch.setDescription("Kontrol pemutaran azan di notifikasi dan layar kunci");
        ch.setLockscreenVisibility(Notification.VISIBILITY_PUBLIC);
        nm.createNotificationChannel(ch);
    }

    @Override
    public void onDestroy() {
        stopPlayerOnly();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
""",
        "BootReceiver.java": """package __PKG__;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

public class BootReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        if (intent == null) return;
        String action = intent.getAction();
        if (Intent.ACTION_BOOT_COMPLETED.equals(action)
            || Intent.ACTION_LOCKED_BOOT_COMPLETED.equals(action)
            || Intent.ACTION_MY_PACKAGE_REPLACED.equals(action)) {
            AzanAlarmScheduler.scheduleFromPrefs(context);
        }
    }
}
""",
        "AzanBridgePlugin.java": """package __PKG__;

import android.Manifest;
import android.app.AlarmManager;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.PowerManager;
import android.provider.Settings;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.getcapacitor.annotation.Permission;
import org.json.JSONArray;

@CapacitorPlugin(
    name = "AzanNative",
    permissions = {
        @Permission(alias = "notifications", strings = { Manifest.permission.POST_NOTIFICATIONS }),
        @Permission(alias = "location", strings = {
            Manifest.permission.ACCESS_COARSE_LOCATION,
            Manifest.permission.ACCESS_FINE_LOCATION
        })
    }
)
public class AzanBridgePlugin extends Plugin {

    @PluginMethod
    public void syncSchedule(PluginCall call) {
        JSONArray items = call.getArray("items");
        if (items == null) {
            call.reject("items required");
            return;
        }
        AzanAlarmScheduler.saveAndSchedule(getContext(), items.toString());
        JSObject res = new JSObject();
        res.put("ok", true);
        res.put("count", items.length());
        call.resolve(res);
    }

    @PluginMethod
    public void testNativeAzan(PluginCall call) {
        int seconds = call.getInt("seconds", 5);
        AzanAlarmScheduler.scheduleTestInSeconds(getContext(), Math.max(1, seconds));
        JSObject res = new JSObject();
        res.put("ok", true);
        call.resolve(res);
    }

    @PluginMethod
    public void stopAzan(PluginCall call) {
        Intent svc = new Intent(getContext(), AzanForegroundService.class);
        svc.setAction(AzanForegroundService.ACTION_STOP);
        getContext().startService(svc);
        JSObject res = new JSObject();
        res.put("ok", true);
        call.resolve(res);
    }

    @PluginMethod
    public void checkCapabilities(PluginCall call) {
        Context ctx = getContext();
        AlarmManager am = (AlarmManager) ctx.getSystemService(Context.ALARM_SERVICE);
        PowerManager pm = (PowerManager) ctx.getSystemService(Context.POWER_SERVICE);

        boolean exactOk = Build.VERSION.SDK_INT < Build.VERSION_CODES.S
            || (am != null && am.canScheduleExactAlarms());
        boolean batteryUnrestricted = Build.VERSION.SDK_INT < Build.VERSION_CODES.M
            || (pm != null && pm.isIgnoringBatteryOptimizations(ctx.getPackageName()));

        JSObject res = new JSObject();
        res.put("exactAlarmAllowed", exactOk);
        res.put("batteryUnrestricted", batteryUnrestricted);
        call.resolve(res);
    }

    @PluginMethod
    public void openExactAlarmSettings(PluginCall call) {
        Context ctx = getContext();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            Intent i = new Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM);
            i.setData(Uri.parse("package:" + ctx.getPackageName()));
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            ctx.startActivity(i);
        }
        call.resolve();
    }

    @PluginMethod
    public void openBatterySettings(PluginCall call) {
        Context ctx = getContext();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            Intent i = new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS);
            i.setData(Uri.parse("package:" + ctx.getPackageName()));
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            ctx.startActivity(i);
        }
        call.resolve();
    }
}
""",
    }

    for name, src in files.items():
        (target_dir / name).write_text(src.replace("__PKG__", pkg), encoding="utf-8")

    if main_file.suffix == ".java":
        main_file.write_text(
            f"""package {pkg};

import android.os.Bundle;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {{
    private QiblaSensorBridge qiblaBridge;

    @Override
    public void onCreate(Bundle savedInstanceState) {{
        registerPlugin(AzanBridgePlugin.class);
        super.onCreate(savedInstanceState);
        if (getBridge() != null && getBridge().getWebView() != null) {{
            qiblaBridge = new QiblaSensorBridge(this, getBridge().getWebView());
        }}
    }}

    @Override
    public void onResume() {{
        super.onResume();
        if (qiblaBridge != null) qiblaBridge.start();
    }}

    @Override
    public void onPause() {{
        if (qiblaBridge != null) qiblaBridge.stop();
        super.onPause();
    }}
}}
""",
            encoding="utf-8",
        )
    else:
        main_file.write_text(
            f"""package {pkg}

import android.os.Bundle
import com.getcapacitor.BridgeActivity

class MainActivity : BridgeActivity() {{
    private var qiblaBridge: QiblaSensorBridge? = null

    override fun onCreate(savedInstanceState: Bundle?) {{
        registerPlugin(AzanBridgePlugin::class.java)
        super.onCreate(savedInstanceState)
        bridge?.webView?.let {{ wv ->
            qiblaBridge = QiblaSensorBridge(this, wv)
        }}
    }}

    override fun onResume() {{
        super.onResume()
        qiblaBridge?.start()
    }}

    override fun onPause() {{
        qiblaBridge?.stop()
        super.onPause()
    }}
}}
""",
            encoding="utf-8",
        )


def update_manifest(pkg: str):
    manifest_path = Path("android/app/src/main/AndroidManifest.xml")
    if not manifest_path.exists():
        return
    tree = ET.parse(manifest_path)
    root = tree.getroot()

    needed_perms = [
        "android.permission.ACCESS_COARSE_LOCATION",
        "android.permission.ACCESS_FINE_LOCATION",
        "android.permission.POST_NOTIFICATIONS",
        "android.permission.SCHEDULE_EXACT_ALARM",
        "android.permission.USE_EXACT_ALARM",
        "android.permission.WAKE_LOCK",
        "android.permission.RECEIVE_BOOT_COMPLETED",
        "android.permission.FOREGROUND_SERVICE",
        "android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK",
        "android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS",
    ]
    existing_perms = {el.attrib.get(f"{{{ANDROID_NS}}}name") for el in root.findall("uses-permission")}
    for perm in needed_perms:
        if perm not in existing_perms:
            root.insert(0, ET.Element("uses-permission", {f"{{{ANDROID_NS}}}name": perm}))

    app_el = root.find("application")
    if app_el is not None:
        existing_components = set()
        for tag in ("receiver", "service"):
            for el in app_el.findall(tag):
                existing_components.add(el.attrib.get(f"{{{ANDROID_NS}}}name"))

        receiver_name = f"{pkg}.AzanReceiver"
        if receiver_name not in existing_components:
            rec = ET.SubElement(app_el, "receiver", {f"{{{ANDROID_NS}}}name": receiver_name, f"{{{ANDROID_NS}}}exported": "false"})
            intent_filter = ET.SubElement(rec, "intent-filter")
            ET.SubElement(intent_filter, "action", {f"{{{ANDROID_NS}}}name": f"{pkg}.ACTION_AZAN_ALARM"})

        stop_name = f"{pkg}.StopAzanReceiver"
        if stop_name not in existing_components:
            stop_rec = ET.SubElement(app_el, "receiver", {f"{{{ANDROID_NS}}}name": stop_name, f"{{{ANDROID_NS}}}exported": "false"})
            stop_filter = ET.SubElement(stop_rec, "intent-filter")
            ET.SubElement(stop_filter, "action", {f"{{{ANDROID_NS}}}name": f"{pkg}.ACTION_STOP_AZAN"})

        boot_name = f"{pkg}.BootReceiver"
        if boot_name not in existing_components:
            boot = ET.SubElement(app_el, "receiver", {f"{{{ANDROID_NS}}}name": boot_name, f"{{{ANDROID_NS}}}exported": "true"})
            boot_filter = ET.SubElement(boot, "intent-filter")
            for act in (
                "android.intent.action.BOOT_COMPLETED",
                "android.intent.action.LOCKED_BOOT_COMPLETED",
                "android.intent.action.MY_PACKAGE_REPLACED",
            ):
                ET.SubElement(boot_filter, "action", {f"{{{ANDROID_NS}}}name": act})

        svc_name = f"{pkg}.AzanForegroundService"
        if svc_name not in existing_components:
            ET.SubElement(
                app_el,
                "service",
                {
                    f"{{{ANDROID_NS}}}name": svc_name,
                    f"{{{ANDROID_NS}}}exported": "false",
                    f"{{{ANDROID_NS}}}foregroundServiceType": "mediaPlayback",
                },
            )

    tree.write(manifest_path, encoding="utf-8", xml_declaration=True)


def update_gradle_version_and_signing():
    gradle_file = Path("android/app/build.gradle")
    if not gradle_file.exists():
        return
    txt = gradle_file.read_text(encoding="utf-8")

    run_raw = os.environ.get("RUN_NUMBER", "1")
    try:
        run_num = max(1, int(re.sub(r"\D", "", run_raw) or "1"))
    except ValueError:
        run_num = 1

    txt = re.sub(r"versionCode\s+\d+", f"versionCode {run_num}", txt)
    txt = re.sub(r'versionName\s+"[^"]+"', f'versionName "1.0.{run_num}"', txt)

    if "signingConfig signingConfigs.release" not in txt:
        txt = txt.replace(
            "buildTypes {\n        release {",
            "signingConfigs {\n"
            "        release {\n"
            '            storeFile file("release-keystore.jks")\n'
            '            storePassword System.getenv("KEYSTORE_PASSWORD")\n'
            '            keyAlias System.getenv("KEY_ALIAS")\n'
            '            keyPassword System.getenv("KEY_PASSWORD")\n'
            "        }\n"
            "    }\n"
            "    buildTypes {\n"
            "        release {\n"
            "            signingConfig signingConfigs.release",
            1,
        )

    gradle_file.write_text(txt, encoding="utf-8")


def main():
    src_root = Path("android/app/src/main/java")
    pkg, main_file = detect_package_and_main(src_root)
    write_java_files(main_file.parent, pkg, main_file)
    update_manifest(pkg)
    update_gradle_version_and_signing()
    print(f"Injected native Qibla & Azan into {main_file.parent} (pkg={pkg})")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
