"""Capture actual Qt widgets from an isolated, synthetic session. No account or API access."""
import os, sys, tempfile
from pathlib import Path
from unittest.mock import patch
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR="2")
from PySide6.QtWidgets import QApplication, QLabel
from PySide6.QtGui import QFontDatabase
from qqbot.gui import Window, Provider, Group, Role
from qqbot.theme import STYLE
from qqbot.store import Store

app = QApplication([])
QFontDatabase.addApplicationFont("C:/Windows/Fonts/msyh.ttc")
app.setStyle("Fusion")
app.setStyleSheet(STYLE)
out = HERE / "screens"
out.mkdir(exist_ok=True)
(HERE.parent / ".build").mkdir(exist_ok=True)
def capture(i, name):
    w.tabs.setCurrentIndex(i)
    app.processEvents()
    w.tabs.tabBar().clearFocus()
    app.processEvents()
    assert w.grab().save(str(out / (name + ".png")))

with tempfile.TemporaryDirectory(dir=HERE.parent / '.build',ignore_cleanup_errors=True) as tmp, patch("qqbot.cloud.create_controller",return_value=None):
    db = Store(Path(':memory:'))
    db.save("provider", Provider(id="book",name="DeepSeek",model="deepseek-chat"))
    db.save("provider", Provider(id="ride",name="通义千问",model="qwen-plus",base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"))
    db.save("role", Role(id="default", name="书友小满", nickname="小满", tone="简短，俏皮",
        prompt="只聊读过的章节。给线索，别剧透。",examples="先看看门口那把伞。"))
    for id_, name in [('camera','摄影师阿光'),('ride','领骑员阿远'),('dev','开发搭档')]:
        db.save('role',Role(id=id_,name=name))
    for j, name in enumerate(['推理读书会','周末骑行社','城市摄影群','开发者社区','产品交流','设计协作','日常讨论','兴趣小组']):
        db.save("group", Group(id=str(10001+j), name=name, enabled=j<6, provider_id='book' if j%2==0 else 'ride',
            role_id=['default','ride','camera','dev'][j%4],automatic=True,keyword_enabled=True,keywords=['线索','小满']))
    for i in range(36):
        sid=db.send_start('10001',str(i),1,"读书会")
        db.send_end(sid,"成功")
    for i, (name,dim,record) in enumerate([
        ("小舟","事实与偏好","在读《雨夜来信》，刚读完第三章。"),
        ("小舟","相处方式","只给线索，不提前揭晓谜底。"),
        ("阿禾","事实与偏好","喜欢短篇推理。"),
        ("南风","事实与偏好","爱读科幻小说。"),
        ("南风","相处方式","推荐书时，附上一句话简介。"),
        ("栗子","事实与偏好","偏爱纸质书。"),
        ("一川","事实与偏好","喜欢交换书单。"),
        ("小云","事实与偏好","每周五参加读书会。"),
        ("阿岚","重要记忆点","下次读书会分享新书。")]):
        with db.db:
            db.db.execute('INSERT INTO member_profiles VALUES(?,?,?,?,?,?,?,?,?,?,0)',
                (str(i),'10001',str(20001+[0,0,1,2,2,3,4,5,6][i]),name,'default',dim,record,'[1]',1795060800-i*65,'有效'))
    w=Window(db, Path(tmp))
    for label in w.findChildren(QLabel):
        if label.text().startswith("数据目录"):
            label.setText("数据目录  QunBan / data  ·  演示数据")
    w.resize(1150,820)
    w.show()
    w.runtime.booted.wait(4)
    app.processEvents()
    w.state_changed(True,"已连接 QQ 60001")
    w.engine_state.setText("回复运行中")
    w.api_state.setText("最近一次回复成功")
    w.feed.setPlainText("20:16:07  已加载群聊配置\n20:16:08  消息引擎已就绪\n20:16:09  已连接 QQ 60001\n20:17:24  推理读书会 · 回答完成\n20:17:51  周末骑行社 · 回答完成")
    capture(0,'home')
    w.editors['provider'].reload('book')
    capture(1,'model')
    w.editors['group'].reload("10001")
    capture(2,'group')
    w.editors['role'].reload('default')
    capture(3,'role')
    m=w.tabs.widget(4)
    m.gid.setText('10001')
    m.refresh()
    m.profile_table.selectRow(0)
    capture(4,'memory')
    w.quit_app()
