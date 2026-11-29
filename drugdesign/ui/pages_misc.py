"""Overview, universal provider settings and About; no signal-reentrant translation."""
import json
from pathlib import Path
from PySide6.QtCore import Qt,QSignalBlocker
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QGroupBox,QFormLayout,
    QScrollArea,QComboBox,QLineEdit,QPushButton,QCheckBox,QSpinBox,QDoubleSpinBox,QPlainTextEdit)
from .. import ai_client,__version__
from ..i18n import available_languages,get_language,set_language
from ..resources import user_data_dir,asset_path
from .workers import Tasks,Busy,database_job
from .ai_widgets import DiagnosticsBox
from ..token_engine import ResponseCache

class OverviewPage(QWidget):
    def __init__(self,db,parent=None):
        super().__init__(parent)
        self._goto=None; self.tasks=Tasks(self)
        lay=QVBoxLayout(self); lay.setContentsMargins(32,32,32,32); lay.setSpacing(24)
        self.title=QLabel(); self.title.setObjectName('H1'); lay.addWidget(self.title)
        self.intro=QLabel(); self.intro.setWordWrap(True); lay.addWidget(self.intro)
        card=QGroupBox('Research workspace'); cl=QVBoxLayout(card)
        self.counts=QLabel('Loading curated knowledge base…'); self.counts.setWordWrap(True); cl.addWidget(self.counts)
        cl.addWidget(QLabel('01  Select an oncology context and explicit biomarker.\n\n02  Generate evidence-oriented AI proposals using your own provider.\n\n03  Review structures, scientific rationale and local descriptor limits.'))
        lay.addWidget(card)
        row=QHBoxLayout(); lay.addLayout(row)
        self.design_btn=QPushButton('Open Design Studio'); self.design_btn.setObjectName('PrimaryBtn')
        self.db_btn=QPushButton('Explore databases'); row.addWidget(self.design_btn); row.addWidget(self.db_btn); row.addStretch()
        self.design_btn.clicked.connect(lambda:self._goto(1) if self._goto else None)
        self.db_btn.clicked.connect(lambda:self._goto(2) if self._goto else None)
        lay.addStretch()
        self.retranslate()
        self.tasks.submit(lambda:database_job(db.path,lambda d:{t:d.count(t) for t in ('amino_acids','receptors','cancers','linkers','chelators','small_molecules')}),
                          lambda counts:self.counts.setText('  ·  '.join(f'{k}: {v}' for k,v in counts.items())),lambda e:self.counts.setText(e))
    def retranslate(self):
        fa=get_language()=='fa'
        self.title.setText('از شواهد تا فرضیه' if fa else 'From evidence to hypothesis')
        self.intro.setText('فقط برای پژوهش — پیشنهادهای هوش مصنوعی نیازمند بررسی تخصصی و اعتبارسنجی آزمایشگاهی هستند.' if fa else
            'DrugDesign / AI Research Studio\nLiterature-oriented peptide and radiopharmaceutical proposals, with transparent local chemistry checks. Research use only; not for clinical decisions.')
    retranslate_ui=retranslate

class SettingsPage(QWidget):
    def __init__(self,on_theme=None,on_language=None,parent=None):
        super().__init__(parent)
        self.on_theme=on_theme; self.on_language=on_language; self.tasks=Tasks(self)
        outer=QVBoxLayout(self); scroll=QScrollArea(); scroll.setWidgetResizable(True); outer.addWidget(scroll)
        body=QWidget(); lay=QVBoxLayout(body); scroll.setWidget(body)
        self.appear_box=QGroupBox('Appearance'); af=QFormLayout(self.appear_box); lay.addWidget(self.appear_box)
        self.theme_combo=QComboBox(); self.theme_combo.addItems(['light','dark'])
        self.lang_combo=QComboBox()
        for code,label in available_languages():self.lang_combo.addItem(label,code)
        af.addRow('Theme',self.theme_combo); af.addRow('Language / زبان',self.lang_combo)
        self.theme_combo.currentTextChanged.connect(lambda mode:self.on_theme(mode) if self.on_theme else None)
        self.lang_combo.currentIndexChanged.connect(self._language)
        self.ai_box=QGroupBox('AI Providers'); form=QFormLayout(self.ai_box); lay.addWidget(self.ai_box)
        self.ai_enabled=QCheckBox('Enable AI requests (selected context is sent to your provider)'); form.addRow(self.ai_enabled)
        self.ai_provider=QComboBox(); self.ai_provider.addItems(list(ai_client.PROVIDER_DEFAULTS))
        self.provider_name=QLineEdit(); self.ai_base=QLineEdit(); self.ai_key=QLineEdit(); self.ai_key.setEchoMode(QLineEdit.Password)
        self.ai_model=QComboBox(); self.ai_model.setEditable(True)
        self.headers=QPlainTextEdit('{}'); self.headers.setMaximumHeight(90)
        self.temp=QDoubleSpinBox(); self.temp.setRange(0,2); self.temp.setSingleStep(.1)
        self.tokens=QSpinBox(); self.tokens.setRange(5,12000)
        self.timeout=QSpinBox(); self.timeout.setRange(5,180); self.timeout.setSuffix(' s')
        self.protocol=QComboBox();self.protocol.addItems(['auto','openai','gemini','anthropic'])
        self.cooldown=QDoubleSpinBox();self.cooldown.setRange(0,120);self.cooldown.setSuffix(' s')
        self.retries=QSpinBox();self.retries.setRange(0,3)
        self.web_provider=QComboBox();self.web_provider.addItems(['duckduckgo','tavily','serper','brave','none'])
        self.web_key=QLineEdit();self.web_key.setEchoMode(QLineEdit.Password)
        self.labels=[]
        for en,fa,w in [('Preset / protocol','سرویس / پروتکل',self.ai_provider),('Provider Name','نام سرویس',self.provider_name),
            ('Base URL','نشانی پایه',self.ai_base),('API Key','کلید API',self.ai_key),('Model ID','شناسه مدل',self.ai_model),
            ('Custom HTTP Headers (JSON)','هدرهای HTTP (JSON)',self.headers),('Temperature','دما',self.temp),('Max Tokens','حداکثر توکن',self.tokens),('Timeout','مهلت',self.timeout),('Wire protocol','پروتکل API',self.protocol),
            ('Request cooldown','فاصله درخواست',self.cooldown),('429/503 retries','تلاش مجدد',self.retries),
            ('Web search backend','جستجوی وب',self.web_provider),('Optional search API key','کلید جستجو',self.web_key)]:
            l=QLabel(en);form.addRow(l,w);self.labels.append((l,en,fa))
        show=QCheckBox('Show API key'); show.toggled.connect(lambda on:self.ai_key.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password)); form.addRow(show)
        self.fetch=QPushButton('Fetch Available Models'); self.ai_test=QPushButton('Test Connection'); self.ai_save=QPushButton('Save Provider')
        self.ai_save.setObjectName('PrimaryBtn')
        for b in (self.fetch,self.ai_test,self.ai_save):form.addRow(b)
        self.busy=Busy(); form.addRow(self.busy)
        self.ai_status=QLabel();self.ai_status.setWordWrap(True);form.addRow(self.ai_status)
        self.diagnostics=DiagnosticsBox();form.addRow(self.diagnostics)
        clear_cache=QPushButton('Clear local AI / literature response cache')
        clear_cache.clicked.connect(lambda:self.tasks.submit(lambda:ResponseCache().clear(),lambda _:self.ai_status.setText('Local cache cleared.'),self._settings_error))
        form.addRow(clear_cache)
        policy=QLabel('Task caps: design 6000, database 2200, chat 1800, connection ping 5 completion tokens. Prompts are limited to 20 KB; literature excerpts to 2800 bytes. Session counters use provider-reported usage only. Search cache expires after 24 h; AI cache after 7 days. Cached scientific responses are stored locally unencrypted; Clear Cache removes them. Windows/environment proxies are detected automatically; TLS verification stays enabled.')
        policy.setWordWrap(True);form.addRow(policy)
        info=QLabel('Credentials and custom headers are encrypted with Windows DPAPI for your Windows account. On other operating systems secrets are session-only. HTTPS is required except for loopback local providers. Preset model IDs are editable examples; availability depends on your account. Model discovery is provider-dependent; manual entry always works.')
        info.setWordWrap(True);lay.addWidget(info);lay.addStretch()
        self.ai_provider.currentTextChanged.connect(self._provider_defaults)
        self.ai_save.clicked.connect(self._save);self.ai_test.clicked.connect(self._test);self.fetch.clicked.connect(self._fetch)
        self._load_ai();self.retranslate()

    def _language(self):
        code=self.lang_combo.currentData()
        if code and code!=get_language():
            set_language(code)
            if self.on_language:self.on_language()
    def _provider_defaults(self,name):
        d=ai_client.PROVIDER_DEFAULTS.get(name,{})
        self.ai_base.setText(d.get('base_url',''));self.ai_model.setCurrentText(d.get('model',''))
        self.provider_name.setText(name)
        self.protocol.setCurrentText('auto')
    def _load_ai(self):
        s=ai_client.load_settings()
        blocker=QSignalBlocker(self.ai_provider)
        self.ai_provider.setCurrentText(s.get('provider','openai'))
        del blocker
        self.ai_enabled.setChecked(bool(s.get('enabled')))
        d=ai_client.PROVIDER_DEFAULTS.get(s.get('provider'),{})
        self.ai_base.setText(s.get('base_url') or d.get('base_url',''));self.ai_model.setCurrentText(s.get('model') or d.get('model',''))
        self.ai_key.setText(s.get('api_key',''));self.provider_name.setText(s.get('provider_name',''))
        self.headers.setPlainText(json.dumps(s.get('custom_headers') or {},indent=2));self.temp.setValue(float(s.get('temperature',.3)))
        self.tokens.setValue(min(12000,int(s.get('max_tokens',6000))));self.timeout.setValue(int(s.get('timeout_seconds',45)))
        self.protocol.setCurrentText(s.get('protocol','auto'));self.cooldown.setValue(float(s.get('cooldown_seconds',3)))
        self.retries.setValue(int(s.get('max_retries',3)));self.web_provider.setCurrentText(s.get('web_provider','duckduckgo'))
        self.web_key.setText(s.get('web_api_key',''))
    def _collect(self):
        return dict(enabled=self.ai_enabled.isChecked(),provider=self.ai_provider.currentText(),provider_name=self.provider_name.text().strip(),
            base_url=self.ai_base.text().strip(),model=self.ai_model.currentText().strip(),api_key=self.ai_key.text().strip(),
            custom_headers=json.loads(self.headers.toPlainText() or '{}'),temperature=self.temp.value(),max_tokens=self.tokens.value(),timeout_seconds=self.timeout.value(),
            protocol=self.protocol.currentText(),cooldown_seconds=self.cooldown.value(),max_retries=self.retries.value(),
            web_provider=self.web_provider.currentText(),web_api_key=self.web_key.text().strip())
    def _save(self):
        try:ai_client.save_settings(self._collect());self.ai_status.setText('Saved securely. AI generation is now available when enabled.')
        except Exception as e:self.ai_status.setText(str(e))
    def _settings_error(self,message):
        self.ai_status.setText('Request failed; expand diagnostics.');self.diagnostics.report(message)
    def _request(self,fn,done):
        try:s=self._collect();ai_client._validate(s)
        except Exception as e:self._settings_error(str(e));return
        self.diagnostics.clear()
        self.ai_test.setEnabled(False);self.fetch.setEnabled(False);self.busy.start('Connecting to provider…')
        self.tasks.submit(lambda:fn(s),lambda v:self._finish(done,v),lambda e:self._finish(self._settings_error,e))
    def _finish(self,callback,result):
        self.busy.stop();self.ai_test.setEnabled(True);self.fetch.setEnabled(True);callback(result)
    def _test(self):
        def done(result):
            if result[0]:self.ai_status.setText('✓ '+result[1])
            else:self._settings_error(result[1])
        self._request(ai_client.test_connection,done)
    def _fetch(self):
        def done(models):
            old=self.ai_model.currentText();self.ai_model.clear();self.ai_model.addItems(models);self.ai_model.setCurrentText(old)
            self.ai_status.setText(f'{len(models)} models returned. Manual model entry is always supported.')
        self._request(ai_client.fetch_models,done)
    def retranslate(self):
        fa=get_language()=='fa'
        self.appear_box.setTitle('ظاهر' if fa else 'Appearance');self.ai_box.setTitle('سرویس‌های هوش مصنوعی' if fa else 'AI Providers')
        for label,en,persian in self.labels:label.setText(persian if fa else en)
        # Do not repopulate combos: signals used to recursively re-enter MainWindow.retranslate.
        blocker=QSignalBlocker(self.lang_combo);self.lang_combo.setCurrentIndex(max(0,self.lang_combo.findData(get_language())));del blocker
    retranslate_ui=retranslate
    def refresh(self):
        # Preserve unsaved user configuration when navigating or translating.
        self.retranslate()

class AboutPage(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent);lay=QVBoxLayout(self)
        logo=QLabel();logo.setPixmap(QPixmap(str(asset_path('assets','logo.svg'))).scaled(96,96,Qt.KeepAspectRatio,Qt.SmoothTransformation));lay.addWidget(logo)
        self.body=QLabel();self.body.setWordWrap(True);lay.addWidget(self.body);lay.addStretch();self.retranslate()
    def retranslate(self):
        self.body.setText(f'DrugDesign {__version__} / AI Research Studio\n\nAI-only proposal generation • RDKit chemical validation • Biopython sequence descriptors\n\nFor research use only. AI citations, structures, receptor specificity, mechanisms and radiochemistry compatibility must be independently reviewed. Computable descriptors do not establish safety, efficacy, affinity or clinical suitability.\n\nLocal data: '+str(user_data_dir()))
    retranslate_ui=retranslate
