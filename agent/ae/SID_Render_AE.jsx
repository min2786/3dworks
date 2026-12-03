// SID Render Monitor - After Effects panel
// Saves the project and sends the queued render-queue items to the SID agent,
// which renders them in the background with aerender (AE stays usable).
// Install: copy into  ...\Adobe After Effects <ver>\Support Files\Scripts\ScriptUI Panels\
// Requires: Edit > Preferences > Scripting & Expressions > "Allow Scripts to Write Files and Access Network"
(function (thisObj) {
    var SPOOL = "C:/SIDRenderMonitor/events/";
    var seq = 0;

    function pad(n, l) { n = String(n); while (n.length < l) { n = "0" + n; } return n; }
    function stamp() {
        var d = new Date(); seq++;
        return "" + d.getFullYear() + pad(d.getMonth() + 1, 2) + pad(d.getDate(), 2) + pad(d.getHours(), 2) +
            pad(d.getMinutes(), 2) + pad(d.getSeconds(), 2) + pad(d.getMilliseconds(), 3) + "0000" + pad(seq, 6);
    }
    function q(s) {
        s = String(s).replace(/\\/g, "\\\\").replace(/"/g, '\\"').replace(/\r?\n/g, "\\n");
        return '"' + s + '"';
    }
    function writeEvt(json) {
        var folder = new Folder(SPOOL);
        if (!folder.exists) { folder.create(); }
        var name = "evt_" + stamp();
        var f = new File(SPOOL + name + ".tmp");
        f.encoding = "UTF-8";
        if (!f.open("w")) { throw new Error("\uc774\ubca4\ud2b8 \ud30c\uc77c\uc744 \uc4f8 \uc218 \uc5c6\uc5b4\uc694: " + f.fsName); }
        f.write(json);
        f.close();
        if (!f.rename(name + ".json")) { throw new Error("\uc774\ubca4\ud2b8 \ud30c\uc77c \uc774\ub984 \ubcc0\uacbd \uc2e4\ud328"); }
    }
    function canWriteFiles() {
        try {
            return app.preferences.getPrefAsLong("Main Pref Section", "Pref_SCRIPTING_FILE_NETWORK_SECURITY") == 1;
        } catch (e) { return true; }
    }

    function sendRender(status) {
        if (!canWriteFiles()) {
            alert("\ud658\uacbd\uc124\uc815 > \uc2a4\ud06c\ub9bd\ud305 \ubc0f \ud45c\ud604\uc2dd > '\uc2a4\ud06c\ub9bd\ud2b8\uac00 \ud30c\uc77c\uc744 \uc4f0\uace0 \ub124\ud2b8\uc6cc\ud06c\uc5d0 \uc561\uc138\uc2a4\ud558\ub3c4\ub85d \ud5c8\uc6a9'\uc744 \ucf1c \uc8fc\uc138\uc694.");
            return;
        }
        var rq = app.project.renderQueue;
        var items = [], outs = [], total = 0;
        for (var i = 1; i <= rq.numItems; i++) {
            var it = rq.item(i);
            if (it.status != RQItemStatus.QUEUED) { continue; }
            var fr = Math.round(it.timeSpanDuration * it.comp.frameRate);
            var first = "";
            for (var m = 1; m <= it.numOutputModules; m++) {
                try {
                    var fp = it.outputModule(m).file.fsName;
                    outs.push(q(fp));
                    if (m == 1) { first = fp; }
                } catch (e1) {}
            }
            total += fr;
            items.push('{"name":' + q(it.comp.name) + ',"frames":' + fr + ',"out":' + q(first) + '}');
        }
        if (items.length == 0) {
            alert("\ub80c\ub354 \ub300\uae30\uc5f4\uc5d0 \ub300\uae30(Queued) \uc0c1\ud0dc\uc778 \ud56d\ubaa9\uc774 \uc5c6\uc5b4\uc694.");
            return;
        }
        if (!app.project.file) {
            if (!app.project.saveWithDialog()) { return; }
        } else {
            app.project.save();
        }
        var aer = new File(Folder.appPackage.fsName + "/aerender.exe");
        var job = "ae_" + stamp();
        writeEvt('{"type":"ae_request","job":' + q(job) +
            ',"project":' + q(app.project.file.fsName) +
            ',"aerender":' + q(aer.fsName) +
            ',"expected":' + total +
            ',"outputs":[' + outs.join(",") + ']' +
            ',"items":[' + items.join(",") + ']}');
        status.text = items.length + "\uac1c \ud56d\ubaa9 (" + total + "\ud504\ub808\uc784)\uc744 \ubc31\uadf8\ub77c\uc6b4\ub4dc \ub80c\ub354\ub85c \ubcf4\ub0c8\uc5b4\uc694.";
        alert("\ubc31\uadf8\ub77c\uc6b4\ub4dc \ub80c\ub354\ub97c \uc2dc\uc791\ud588\uc5b4\uc694.\n\uc9c4\ud589 \uc0c1\ud669\uc740 \uc6f9\uacfc \ud154\ub808\uadf8\ub7a8\uc5d0\uc11c \ud655\uc778\ud558\uc138\uc694.\n\n\uac19\uc740 \ud56d\ubaa9\uc744 AE\uc758 \ub80c\ub354 \ubc84\ud2bc\uc73c\ub85c \ub610 \ub80c\ub354\ud558\uc9c0 \ub9c8\uc138\uc694.");
    }

    function buildUI(obj) {
        var w = (obj instanceof Panel) ? obj : new Window("palette", "SID \ub80c\ub354", undefined, { resizeable: true });
        w.orientation = "column";
        w.alignChildren = ["fill", "top"];
        var info = w.add("statictext", undefined, "\ud504\ub85c\uc81d\ud2b8\ub97c \uc800\uc7a5\ud55c \ub4a4 \ub300\uae30\uc5f4\uc758 \ud56d\ubaa9\uc744 \ubc31\uadf8\ub77c\uc6b4\ub4dc\ub85c \ub80c\ub354\ud574\uc694.", { multiline: true });
        var btn = w.add("button", undefined, "\ubc31\uadf8\ub77c\uc6b4\ub4dc \ub80c\ub354 + \uc54c\ub9bc");
        btn.preferredSize.height = 36;
        var status = w.add("statictext", undefined, "", { multiline: true });
        status.preferredSize.height = 40;
        btn.onClick = function () {
            try { sendRender(status); } catch (e) { alert("SID \ub80c\ub354 \uc624\ub958: " + e.toString()); }
        };
        if (w instanceof Window) { w.center(); w.show(); } else { w.layout.layout(true); }
        return w;
    }

    buildUI(thisObj);
})(this);
