"""
MainActivity bytecode for the Comic Reader app.

A minimal WebView shell: loads assets/index.html into a WebView bound to the
readcomicsonline.ru origin so the SPA can fetch site pages same-origin.
Everything else (UI, scraping, library) lives in the HTML/JS asset.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'tools'))
from dexasm import DexBuilder, ACC_PUBLIC, ACC_PRIVATE, ACC_PROTECTED, ACC_CONSTRUCTOR

PKG = 'Lcom/comics/marveldc/'
ACTIVITY = PKG + 'MainActivity;'
FIELD_WV = ACTIVITY + '->webView:Landroid/webkit/WebView;'
GET_ASSETS = 'Landroid/content/ContextWrapper;->getAssets()Landroid/content/res/AssetManager;'


def build_dex():
    d = DexBuilder()
    c = d.cls(ACTIVITY, super_='Landroid/app/Activity;', access=ACC_PUBLIC)
    c.field('webView', 'Landroid/webkit/WebView;', access=ACC_PRIVATE)

    # ---- constructor ----
    m = c.method('<init>', '()V', access=ACC_PUBLIC | ACC_CONSTRUCTOR, registers=1, ins=1)
    m.i('invoke-direct', [0], ref='Landroid/app/Activity;-><init>()V')
    m.i('return-void')

    # ---- onCreate(Bundle) ----
    # v0..v8 locals, v9 = p0, v10 = p1
    m = c.method('onCreate', '(Landroid/os/Bundle;)V', access=ACC_PROTECTED,
                 registers=11, ins=2)
    m.i('invoke-super', ['p0', 'p1'], ref='Landroid/app/Activity;->onCreate(Landroid/os/Bundle;)V')

    # v0 = new WebView(this)
    m.i('new-instance', [0], ref='Landroid/webkit/WebView;')
    m.i('invoke-direct', [0, 'p0'], ref='Landroid/webkit/WebView;-><init>(Landroid/content/Context;)V')
    m.i('iput-object', [0, 'p0'], ref=FIELD_WV)

    # settings in v1
    m.i('invoke-virtual', [0], ref='Landroid/webkit/WebView;->getSettings()Landroid/webkit/WebSettings;')
    m.i('move-result-object', [1])
    m.i('const/4', [2], lit=1)
    for meth in ('setJavaScriptEnabled(Z)V', 'setDomStorageEnabled(Z)V',
                 'setUseWideViewPort(Z)V', 'setLoadWithOverviewMode(Z)V',
                 'setBuiltInZoomControls(Z)V', 'setAllowFileAccess(Z)V',
                 'setAllowUniversalAccessFromFileURLs(Z)V'):
        m.i('invoke-virtual', [1, 2], ref='Landroid/webkit/WebSettings;->' + meth)
    m.i('const/4', [3], lit=0)
    m.i('invoke-virtual', [1, 3], ref='Landroid/webkit/WebSettings;->setDisplayZoomControls(Z)V')
    m.i('invoke-virtual', [1, 3], ref='Landroid/webkit/WebSettings;->setMixedContentMode(I)V')

    # read assets/index.html -> v5 (String)
    m.i('invoke-virtual', ['p0'], ref=GET_ASSETS)
    m.i('move-result-object', [4])
    m.i('const-string', [5], ref='index.html')
    m.i('invoke-virtual', [4, 5],
        ref='Landroid/content/res/AssetManager;->open(Ljava/lang/String;)Ljava/io/InputStream;')
    m.i('move-result-object', [4])
    m.i('new-instance', [5], ref='Ljava/io/ByteArrayOutputStream;')
    m.i('invoke-direct', [5], ref='Ljava/io/ByteArrayOutputStream;-><init>()V')
    m.i('const/16', [6], lit=0x2000)
    m.i('new-array', [6, 6], ref='[B')
    m.label('loop')
    m.i('invoke-virtual', [4, 6], ref='Ljava/io/InputStream;->read([B)I')
    m.i('move-result', [7])
    m.i('if-gtz', [7], label='done')
    m.i('const/4', [8], lit=0)
    m.i('invoke-virtual', [5, 6, 8, 7], ref='Ljava/io/ByteArrayOutputStream;->write([BII)V')
    m.i('goto', [], label='loop')
    m.label('done')
    m.i('invoke-virtual', [4], ref='Ljava/io/InputStream;->close()V')
    m.i('invoke-virtual', [5], ref='Ljava/io/ByteArrayOutputStream;->toByteArray()[B')
    m.i('move-result-object', [4])
    m.i('new-instance', [5], ref='Ljava/lang/String;')
    m.i('const-string', [6], ref='UTF-8')
    m.i('invoke-direct', [5, 4, 6], ref='Ljava/lang/String;-><init>([BLjava/lang/String;)V')

    # webView.loadDataWithBaseURL(base, html, "text/html", "utf-8", base)
    m.i('move-object', [3, 0])                       # v3 = webView
    m.i('const-string', [4], ref='https://readcomicsonline.ru/')
    m.i('const-string', [6], ref='text/html')
    m.i('const-string', [7], ref='utf-8')
    m.i('move-object', [8, 4])                       # historyUrl = base
    m.i('invoke-virtual/range', [3, 6],
        ref='Landroid/webkit/WebView;->loadDataWithBaseURL(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)V')

    # setContentView(webView)
    m.i('invoke-virtual', ['p0', 0], ref='Landroid/app/Activity;->setContentView(Landroid/view/View;)V')
    m.i('return-void')

    # ---- onBackPressed() ----
    m = c.method('onBackPressed', '()V', access=ACC_PUBLIC, registers=3, ins=1)
    m.i('iget-object', [0, 2], ref=FIELD_WV)
    m.i('if-eqz', [0], label='super')
    m.i('invoke-virtual', [0], ref='Landroid/webkit/WebView;->canGoBack()Z')
    m.i('move-result', [1])
    m.i('if-eqz', [1], label='super')
    m.i('invoke-virtual', [0], ref='Landroid/webkit/WebView;->goBack()V')
    m.i('return-void')
    m.label('super')
    m.i('invoke-super', [2], ref='Landroid/app/Activity;->onBackPressed()V')
    m.i('return-void')

    # ---- onResume() ----
    m = c.method('onResume', '()V', access=ACC_PROTECTED, registers=2, ins=1)
    m.i('invoke-super', [1], ref='Landroid/app/Activity;->onResume()V')
    m.i('iget-object', [0, 1], ref=FIELD_WV)
    m.i('if-eqz', [0], label='end')
    m.i('invoke-virtual', [0], ref='Landroid/webkit/WebView;->onResume()V')
    m.label('end')
    m.i('return-void')

    # ---- onPause() ----
    m = c.method('onPause', '()V', access=ACC_PROTECTED, registers=2, ins=1)
    m.i('iget-object', [0, 1], ref=FIELD_WV)
    m.i('if-eqz', [0], label='end')
    m.i('invoke-virtual', [0], ref='Landroid/webkit/WebView;->onPause()V')
    m.label('end')
    m.i('invoke-super', [1], ref='Landroid/app/Activity;->onPause()V')
    m.i('return-void')

    return d.build()


if __name__ == '__main__':
    blob = build_dex()
    out = sys.argv[1] if len(sys.argv) > 1 else 'classes.dex'
    with open(out, 'wb') as f:
        f.write(blob)
    print(f'wrote {out} ({len(blob)} bytes)')
