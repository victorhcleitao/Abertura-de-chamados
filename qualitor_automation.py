# Restored from bytecode disassembly (Python 3.12)
# File: qualitor_automation.py

"""Qualitor Web Automation - Core module
Headless Selenium automation for opening chamados on qualitor web
"""
import os
import sys
import time
import json
import re
import threading
import traceback
import tempfile
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed
import queue
from selenium import webdriver
from selenium.webdriver.edge.service import Service as EdgeService
from selenium.webdriver.edge.options import Options as EdgeOptions
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import Select
from selenium.common.exceptions import WebDriverException, NoSuchElementException, TimeoutException
from webdriver_manager.microsoft import EdgeChromiumDriverManager

if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = BASE_DIR
URL_BASE = 'https://helpdesk-sme.netcenter.com.br'
URL_LOGIN = f'{URL_BASE}/login.php'

from service_tree import SERVICE_TREE
from cres_list import CRES


class QualitorAutomation:

    def __init__(self, usuario=None, senha=None, headless=True, output_dir='services_dump_v9', progress_callback=None, user_data_dir=None, driver_path=None, worker_name=''):
        self.usuario = usuario or os.environ.get('QUALITOR_USER', '')
        self.senha = senha or os.environ.get('QUALITOR_PASS', '')
        if not self.usuario or not self.senha:
            raise ValueError('Credenciais nao fornecidas. Defina QUALITOR_USER e QUALITOR_PASS ou passe usuario/senha.')
        self.headless = headless
        self.output_dir = os.path.join(DATA_DIR, output_dir)
        self.progress = progress_callback
        self.user_data_dir = user_data_dir
        self.driver_path = driver_path
        self.worker_name = worker_name
        self.driver = None
        self.main_handle = None
        self.form_handle = None
        self.last_cdchamado = None
        self._log_file = None
        self._setup_log_file()
        self._log('QualitorAutomation inicializado')

    def _setup_log_file(self):
        try:
            log_dir = os.path.join(DATA_DIR, 'logs')
            os.makedirs(log_dir, exist_ok=True)
            ts = time.strftime('%Y%m%d_%H%M%S')
            log_path = os.path.join(log_dir, f'serviceflow_{ts}.log')
            self._log_file = open(log_path, 'w', encoding='utf-8')
        except Exception:
            pass

    def _log(self, msg):
        ts = time.strftime('%H:%M:%S')
        prefix = f'{self.worker_name} ' if self.worker_name else ''
        full = f'[{ts}] {prefix}{msg}\n'
        if self._log_file:
            try:
                self._log_file.write(full)
                self._log_file.flush()
            except Exception:
                pass
        if self.progress:
            try:
                self.progress(full)
            except Exception:
                pass
        print(full, end='')

    def _wait_for_condition(self, fn, timeout=30, interval=0.5, desc=''):
        for _ in range(int(timeout / interval)):
            try:
                res = fn()
                if res:
                    return res
            except Exception:
                pass
            time.sleep(interval)
        return None

    def start_browser(self):
        opts = EdgeOptions()
        if self.headless:
            opts.add_argument('--headless=new')
        opts.add_argument('--window-size=1920,1080')
        opts.add_argument('--disable-blink-features=AutomationControlled')
        opts.add_argument('--no-first-run')
        opts.add_argument('--no-default-browser-check')
        opts.add_argument('--disable-gpu')
        opts.add_argument('--disable-dev-shm-usage')
        opts.add_argument('--disable-popup-blocking')
        opts.add_argument('--disable-notifications')
        opts.add_experimental_option('excludeSwitches', ['enable-automation', 'enable-logging'])
        if self.user_data_dir:
            opts.add_argument(f'--user-data-dir={self.user_data_dir}')
        prefs = {
            'profile.default_content_settings.popups': 1,
            'download.default_directory': self.output_dir
        }
        opts.add_experimental_option('prefs', prefs)

        if self.driver_path:
            svc = EdgeService(self.driver_path)
            self.driver = webdriver.Edge(service=svc, options=opts)
        else:
            try:
                svc = EdgeService(EdgeChromiumDriverManager().install())
                self.driver = webdriver.Edge(service=svc, options=opts)
            except Exception:
                self.driver = webdriver.Edge(options=opts)

        self.driver.set_script_timeout(30)
        self.main_handle = self.driver.current_window_handle
        self._log('Navegador iniciado' + (' (headless)' if self.headless else ''))

    def close(self):
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None
            self._log('Navegador fechado')
        if self._log_file:
            try:
                self._log_file.close()
            except Exception:
                pass
            self._log_file = None

    def login(self):
        self._log('Login...')
        self.driver.get(URL_LOGIN)
        self._wait_for_condition(
            lambda: len(self.driver.find_elements(By.ID, 'cdusuario')) > 0,
            timeout=15,
            desc='pagina login'
        )

        user_el = self.driver.find_element(By.ID, 'cdusuario')
        user_el.click()
        user_el.send_keys(self.usuario)
        ActionChains(self.driver).send_keys(Keys.TAB).perform()

        self._wait_for_condition(
            lambda: self.driver.find_element(By.ID, 'cdsenha').get_attribute('disabled') is None,
            timeout=10,
            desc='campo senha'
        )

        try:
            sel = Select(self.driver.find_element(By.ID, 'cdconexao'))
            for opt in sel.options:
                if 'SME' in opt.text.upper():
                    sel.select_by_visible_text(opt.text.strip())
                    self._log(f'Conexao: {opt.text.strip()}')
                    break
        except Exception:
            pass

        pwd_el = self.driver.find_element(By.ID, 'cdsenha')
        pwd_el.click()
        pwd_el.send_keys(self.senha)

        self.driver.find_element(By.ID, 'btnLogin').click()

        login_ok = self._wait_for_condition(
            lambda: 'login' not in self.driver.current_url.lower(),
            timeout=20,
            desc='redirect pos-login'
        )
        if not login_ok:
            raise RuntimeError('Login falhou!')

        self.main_handle = self.driver.current_window_handle
        self._log('Login OK')

    def menu_navigate(self):
        self._log('Navegando menu do portal...')
        self.driver.switch_to.default_content()
        if 'login' in self.driver.current_url.lower() or not self.driver.find_elements(By.ID, 'mnuHd_Solicitacao'):
            self._log('Sessao desconectada, relogando...')
            self.login()
            self.driver.switch_to.default_content()
        try:
            parent_menu = self.driver.find_element(By.ID, 'mnuHd_Solicitacao')
            ActionChains(self.driver).move_to_element(parent_menu).perform()
            time.sleep(0.5)
            nova_req = self.driver.find_element(By.XPATH, "//a[contains(text(),'Nova requisição de serviço')]")
            nova_req.click()
        except Exception:
            js = """
                var links = document.querySelectorAll('a.menu-label');
                for (var i = 0; i < links.length; i++) {
                    if (links[i].textContent.trim() === 'Nova requisição de serviço') {
                        links[i].click();
                        return;
                    }
                }
                var li = document.querySelector('li[nrmenu="730"]');
                if (li) li.click();
            """
            self.driver.execute_script(js)

        time.sleep(2.0)
        iframe = self.driver.find_element(By.ID, 'framePrincipal')
        self.driver.switch_to.frame(iframe)
        self._log('Menu navegado com sucesso')
        return True

    def set_contact_and_load_services(self, contact_id='261'):
        self._log(f'Configurando contato {contact_id}...')
        contato_ok = False
        for attempt in range(5):
            self.driver.execute_script(f"""
                var c = document.getElementById('cdcontato');
                if (c) {{
                    c.value = '{contact_id}';
                    c.dispatchEvent(new Event('blur'));
                    if (typeof objcdcontato !== 'undefined' && objcdcontato.searchMultiValues)
                        objcdcontato.searchMultiValues();
                }}
            """)
            time.sleep(1)
            val = self.driver.execute_script("return document.getElementById('cdcontato') ? document.getElementById('cdcontato').value : null;")
            if str(val) == str(contact_id):
                contato_ok = True
                break
        if not contato_ok:
            self._log('AVISO: nao foi possivel definir contato, tentando mesmo assim...')
        self.driver.execute_script("if (typeof processPesquisa === 'function') processPesquisa();")
        svc_count = 0
        for _ in range(30):
            time.sleep(1)
            svc_count = self.driver.execute_script("""
                var div = document.getElementById('divServicos');
                if (!div) return -1;
                return div.querySelectorAll('[id^="btnActionService"]').length;
            """)
            if svc_count and svc_count > 0:
                self._log(f'{svc_count} servicos carregados')
                return svc_count
        raise RuntimeError('Nenhum servico carregado apos contato')

    def click_service_by_id(self, service_cd):
        self.driver.execute_script(f"""
            var btn = document.getElementById('btnActionService{service_cd}');
            if (btn) {{
                eval(btn.getAttribute('onclick'));
            }}
        """)
        time.sleep(1.5)

    def click_service_path(self, service_path):
        parents = service_path[:-1] if len(service_path) > 1 else []
        for cd in parents:
            try:
                self.driver.switch_to.window(self.main_handle)
                self.driver.switch_to.default_content()
                iframe = self.driver.find_element(By.ID, 'framePrincipal')
                self.driver.switch_to.frame(iframe)
            except Exception:
                pass
            self._log(f'Aguardando servico pai {cd}...')
            self._wait_for_condition(
                lambda: self.driver.execute_script(f"return !!document.getElementById('btnActionService{cd}');"),
                timeout=20,
                desc=f'btnActionService{cd} present'
            )
            self._log(f'Clicando servico pai {cd}...')
            self.driver.execute_script(f"""
                window.hasGatewayServicoBefore = false;
                window.hasGatewayServicoAfter = false;
                var btn = document.getElementById('btnActionService{cd}');
                if (btn) {{
                    var oc = btn.getAttribute('onclick');
                    if (oc) eval(oc);
                    else btn.click();
                }} else if (typeof searchService === 'function') {{
                    searchService({cd}, 1, true, false, '');
                }}
            """)
            time.sleep(1.0)
            self._wait_for_condition(
                lambda: self.driver.execute_script("return (typeof hasActiveRequest !== 'function' || !hasActiveRequest());"),
                timeout=15,
                desc='after parent click'
            )
            time.sleep(0.5)
        return True

    def open_form_for_leaf(self, leaf_cd):
        for h in self.driver.window_handles:
            if h != self.main_handle:
                try:
                    self.driver.switch_to.window(h)
                    if 'viewQForm' in self.driver.current_url:
                        self.form_handle = h
                        self._log(f'Formulario ja aberto: {self.driver.current_url[:100]}...')
                        return True
                except Exception:
                    pass

        try:
            self.driver.switch_to.window(self.main_handle)
            self.driver.switch_to.default_content()
            iframe = self.driver.find_element(By.ID, 'framePrincipal')
            self.driver.switch_to.frame(iframe)
        except Exception:
            pass

        self._log(f'Aguardando botao do servico folha {leaf_cd}...')
        btn_present = self._wait_for_condition(
            lambda: self.driver.execute_script(f"return !!document.getElementById('btnActionService{leaf_cd}');"),
            timeout=25,
            interval=0.5,
            desc=f'btnActionService{leaf_cd} present'
        )
        if not btn_present:
            div_info = self.driver.execute_script("""
                var div = document.getElementById('divServicos');
                if (!div) return 'divServicos null';
                var btns = Array.from(div.querySelectorAll('[id^="btnActionService"]')).map(function(b) {
                    return b.id + '(' + b.innerText.trim() + ')';
                });
                return btns.join(', ');
            """)
            self._log(f'Botoes presentes em divServicos: {div_info}')
            raise RuntimeError(f'Botao do servico folha {leaf_cd} nao apareceu em divServicos!')

        old_handles = set(self.driver.window_handles)
        self._log(f'Clicando servico folha {leaf_cd}...')
        self.driver.execute_script(f"""
            window.hasGatewayServicoBefore = false;
            window.hasGatewayServicoAfter = false;
            var btn = document.getElementById('btnActionService{leaf_cd}');
            if (btn) {{
                var oc = btn.getAttribute('onclick');
                if (oc) eval(oc);
                else btn.click();
            }}
        """)

        form_handle = None
        for _ in range(40):
            time.sleep(0.5)
            new_handles = set(self.driver.window_handles) - old_handles
            for nh in new_handles:
                try:
                    self.driver.switch_to.window(nh)
                    if 'viewQForm' in self.driver.current_url or 'about:blank' in self.driver.current_url:
                        form_handle = nh
                        break
                except Exception:
                    pass
            if form_handle:
                break
            for h in self.driver.window_handles:
                if h != self.main_handle:
                    try:
                        self.driver.switch_to.window(h)
                        if 'viewQForm' in self.driver.current_url:
                            form_handle = h
                            break
                    except Exception:
                        pass
            if form_handle:
                break

        if not form_handle:
            self._log(f'AVISO: retry click servico folha {leaf_cd}...')
            try:
                self.driver.switch_to.window(self.main_handle)
                self.driver.switch_to.default_content()
                iframe = self.driver.find_element(By.ID, 'framePrincipal')
                self.driver.switch_to.frame(iframe)
            except Exception:
                pass
            self.driver.execute_script(f"""
                window.hasGatewayServicoBefore = false;
                window.hasGatewayServicoAfter = false;
                var btn = document.getElementById('btnActionService{leaf_cd}');
                if (btn) {{
                    var oc = btn.getAttribute('onclick');
                    if (oc) eval(oc);
                    else btn.click();
                }}
            """)
            for _ in range(30):
                time.sleep(0.5)
                for h in self.driver.window_handles:
                    if h != self.main_handle:
                        try:
                            self.driver.switch_to.window(h)
                            if 'viewQForm' in self.driver.current_url or 'about:blank' in self.driver.current_url:
                                form_handle = h
                                break
                        except Exception:
                            pass
                if form_handle:
                    break

        if not form_handle:
            raise RuntimeError(f'Nenhuma janela de formulario aberta para servico {leaf_cd}')

        self.form_handle = form_handle
        self.driver.switch_to.window(self.form_handle)
        self._wait_for_condition(
            lambda: 'viewQForm' in self.driver.current_url and 'about:blank' not in self.driver.current_url,
            timeout=15,
            desc='form url'
        )
        self._log(f'Formulario aberto: {self.driver.current_url[:100]}...')
        return True

    def fill_form(self, tipo, cre_value, school_value, titulo, descricao):
        self._wait_for_condition(
            lambda: len(self.driver.find_elements(By.ID, 'fldTipo')) > 0,
            timeout=15,
            desc='fldTipo'
        )
        self._wait_for_condition(
            lambda: (self.driver.execute_script("return (typeof hasActiveRequest !== 'function' || !hasActiveRequest()) && (typeof firstLoadForm === 'undefined' || !firstLoadForm);")),
            timeout=15,
            desc='form initial settlement'
        )
        time.sleep(1.0)

        set_select_js = """
            window._sf_setSelect = function(id, val) {
                var el = document.getElementById(id);
                if (!el) return { error: id + ' not found' };
                
                var found = false;
                var padded = val.toString().padStart(2, '0');
                var stripped = parseInt(val, 10).toString();
                
                for (var i = 0; i < el.options.length; i++) {
                    var ov = el.options[i].value;
                    if (ov == val || ov == padded || ov == stripped) {
                        el.selectedIndex = i;
                        found = true;
                        break;
                    }
                }
                if (!found) {
                    for (var i = 0; i < el.options.length; i++) {
                        var ot = el.options[i].text.toLowerCase();
                        if (ot.includes(padded + 'ª') || ot.includes(stripped + 'ª') || ot.startsWith(padded) || ot.startsWith(stripped)) {
                            el.selectedIndex = i;
                            found = true;
                            break;
                        }
                    }
                }
                if (found) {
                    el.dispatchEvent(new Event('change', { bubbles: true }));
                    if (typeof $j !== 'undefined') $j(el).trigger('change');
                    return { ok: true, val: el.value, text: el.options[el.selectedIndex] ? el.options[el.selectedIndex].text : '' };
                }
                return { error: 'option ' + val + ' not found in ' + id };
            };
        """
        self.driver.execute_script(set_select_js)

        res_tipo = self.driver.execute_script(f"return window._sf_setSelect('fldTipo', '{tipo}');")
        self._log(f'fldTipo: {res_tipo}')
        self._wait_for_condition(
            lambda: self.driver.execute_script("return (typeof hasActiveRequest !== 'function' || !hasActiveRequest());"),
            timeout=10,
            desc='after fldTipo change'
        )
        time.sleep(0.8)

        res_cre = self.driver.execute_script(f"return window._sf_setSelect('fldCentroCusto', '{cre_value}');")
        self._log(f'fldCentroCusto: {res_cre}')
        self._wait_for_condition(
            lambda: self.driver.execute_script("return (typeof hasActiveRequest !== 'function' || !hasActiveRequest());"),
            timeout=10,
            desc='after fldCentroCusto change'
        )
        time.sleep(1.0)

        self._wait_for_condition(
            lambda: self.driver.execute_script(f"""
                var sel = document.getElementById('fldDepartamento');
                if (!sel) return false;
                var opts = sel.querySelectorAll('option[value="{school_value}"]');
                return opts.length > 0;
            """),
            timeout=15,
            desc='fldDepartamento options'
        )

        res_dept = self.driver.execute_script(f"return window._sf_setSelect('fldDepartamento', '{school_value}');")
        self._log(f'fldDepartamento: {res_dept}')
        self._wait_for_condition(
            lambda: self.driver.execute_script("return (typeof hasActiveRequest !== 'function' || !hasActiveRequest());"),
            timeout=10,
            desc='after fldDepartamento change'
        )
        time.sleep(0.5)

        esc_titulo = titulo.replace('\\', '\\\\').replace("'", "\\'").replace('\n', '\\n')
        esc_desc = descricao.replace('\\', '\\\\').replace("'", "\\'").replace('\n', '\\n')
        self.driver.execute_script(f"""
            var el = document.getElementById('fldTitulo');
            if (el) {{ el.value = '{esc_titulo}'; el.dispatchEvent(new Event('change')); }}
            var ed = document.getElementById('fldDescricao');
            if (ed) {{ ed.value = '{esc_desc}'; ed.dispatchEvent(new Event('change')); }}
        """)
        time.sleep(0.5)

        vals = self.driver.execute_script("""
            function g(id) {
                var el = document.getElementById(id);
                if (!el) return 'N/A';
                if (el.tagName === 'SELECT') {
                    return el.selectedIndex >= 0 && el.options[el.selectedIndex] ? el.options[el.selectedIndex].value : '';
                }
                return el.value || '';
            }
            return {
                tipo: g('fldTipo'),
                cre: g('fldCentroCusto'),
                dept: g('fldDepartamento'),
                titulo: g('fldTitulo')
            };
        """)
        self._log(f'Pre-submit: {json.dumps(vals)}')

        if not vals.get('cre'):
            raise RuntimeError(f'Campo Coordenadoria Regional (fldCentroCusto) nao foi selecionado! Valor={cre_value}')
        if not vals.get('dept'):
            raise RuntimeError(f'Campo Escola/Departamento (fldDepartamento) nao foi selecionado! Valor={school_value}')

        return True

    def _detect_dialog(self):
        return self.driver.execute_script('''
            var qalert = document.querySelector('#divAlert');
            if (qalert && qalert.style.display !== 'none' && qalert.offsetParent !== null && qalert.innerText.trim().length > 0) {
                return qalert.innerText.trim();
            }
            var all = document.querySelectorAll('.modal.show, .modal:not([style*="display: none"]), [class*="alert"]');
            for (var i = 0; i < all.length; i++) {
                if (all[i].innerText.trim().length > 0) return all[i].innerText.trim();
            }
            return null;
        ''')

    def _click_dialog_confirm(self):
        return self.driver.execute_script('''
            var btn = document.getElementById('btnYES');
            if (btn && btn.offsetParent !== null) {
                btn.disabled = false;
                btn.removeAttribute('disabled');
                eval(btn.getAttribute('onclick'));
                return true;
            }
            var dialog = document.querySelector('#divAlert, .modal.show, .modal:not([style*="display: none"]), [id*="Alert"], [id*="Dialog"]');
            if (dialog && dialog.offsetParent !== null) {
                var btns = dialog.querySelectorAll('button, a, input[type="button"], input[type="submit"]');
                for (var i = 0; i < btns.length; i++) {
                    var t = (btns[i].innerText || btns[i].value || '').trim().toLowerCase();
                    if (t === 'sim' || t === 'ok' || t === 'confirmar') {
                        btns[i].disabled = false;
                        btns[i].removeAttribute('disabled');
                        btns[i].click();
                        return true;
                    }
                }
            }
            var all = document.querySelectorAll('button, a, input[type="button"], input[type="submit"]');
            for (var i = 0; i < all.length; i++) {
                var t = (all[i].innerText || all[i].value || '').trim().toLowerCase();
                if ((t === 'sim' || t === 'confirmar') && all[i].offsetParent !== null) {
                    all[i].disabled = false;
                    all[i].removeAttribute('disabled');
                    all[i].click();
                    return true;
                }
            }
            return false;
        ''')

    def _find_chamado_window(self):
        for _ in range(30):
            time.sleep(0.5)
            for h in self.driver.window_handles:
                if h == self.main_handle:
                    continue
                if h == self.form_handle:
                    continue
                try:
                    self.driver.switch_to.window(h)
                    if 'cadastro_chamado' in self.driver.current_url:
                        return h
                except Exception:
                    continue
        return None

    def submit_and_confirm(self, fechar_chamado=False, service_name='', solucao_texto='Chamado realizado com sucesso.'):
        self._log('Submetendo formulario...')
        self.driver.execute_script("""
            var btn = document.querySelector('button[id*="btncomponent"]');
            if (btn) {
                btn.disabled = false;
                btn.removeAttribute('disabled');
                if (typeof processButton === 'function') processButton(btn);
                else btn.click();
            }
        """)

        dialog_text = self._wait_for_condition(
            self._detect_dialog,
            timeout=20,
            desc='dialog'
        )

        if dialog_text:
            self._log(f'Dialogo: {dialog_text[:120]}...')
            d_low = dialog_text.lower()
            if 'alerta' in d_low or 'erro' in d_low or 'selecione' in d_low or 'obrigat' in d_low:
                self._click_dialog_confirm()
                raise RuntimeError(f'Qualitor rejeitou o formulario com alerta: {dialog_text.strip()}')
            elif 'gerado com sucesso' in d_low or 'deseja visualiz' in d_low or 'confirma' in d_low:
                self._log('Confirmacao detectada, clicando Sim...')
                self._click_dialog_confirm()
            else:
                self._log('Dialogo desconhecido, tentando confirmar...')
                self._click_dialog_confirm()
        else:
            self._log('AVISO: dialogo nao detectado, tentando clicar confirmacao...')
            self._click_dialog_confirm()

        self._log('Aguardando janela do chamado...')
        chamado_handle = self._find_chamado_window()
        if not chamado_handle:
            raise RuntimeError('Janela do chamado nao encontrada!')

        self.driver.switch_to.window(chamado_handle)
        self._log(f'Janela do chamado aberta: {self.driver.current_url}')
        m = re.search(r'cdchamado=(\d+)', self.driver.current_url)
        if m:
            self.last_cdchamado = m.group(1)
            self._log(f'Numero do chamado detectado: {self.last_cdchamado}')

        self._wait_for_condition(
            lambda: self.driver.execute_script("return document.readyState === 'complete';"),
            timeout=15,
            desc='chamado page ready'
        )

        btn_started = False
        has_btn = False

        for _ in range(25):
            time.sleep(0.5)
            try:
                has_btn = self.driver.execute_script("return !!document.getElementById('btnStart');")
                if has_btn:
                    break
            except Exception:
                pass
            try:
                iframe = self.driver.find_element(By.ID, 'framePrincipal')
                self.driver.switch_to.frame(iframe)
                has_btn = self.driver.execute_script("return !!document.getElementById('btnStart');")
                if has_btn:
                    break
                self.driver.switch_to.default_content()
            except Exception:
                try:
                    self.driver.switch_to.default_content()
                except Exception:
                    pass

        if has_btn:
            self._log('Iniciando atendimento do chamado (atribuindo ao usuario logado)...')
            self.driver.execute_script("""
                var b = document.getElementById('btnStart');
                if (b) {
                    b.disabled = false;
                    b.removeAttribute('disabled');
                    b.click();
                } else if (typeof checkScreenData === 'function') {
                    checkScreenData(function(){ insertAcompanhamento(undefined, undefined, 1); });
                } else if (typeof processStart === 'function') {
                    processStart();
                }
            """)

            def _check_attendance_done():
                return self.driver.execute_script("""
                    var ajaxActive = 0;
                    if (typeof Ajax !== 'undefined' && Ajax.activeRequestCount) ajaxActive += Ajax.activeRequestCount;
                    if (typeof jQuery !== 'undefined' && jQuery.active) ajaxActive += jQuery.active;
                    if (typeof hasActiveRequest === 'function' && hasActiveRequest()) ajaxActive += 1;

                    var b = document.getElementById('btnStart');
                    var resp = document.getElementById('cdresponsavel');
                    var nm = document.getElementById('nmresponsavel');
                    var sit = document.getElementById('cdsituacao');

                    var hasResp = (resp && resp.value && resp.value.trim() !== '') || (nm && nm.value && nm.value.trim() !== '');
                    var isStarted = (sit && (sit.value === '3' || sit.value === '7'));
                    var btnDisabled = (!b || b.disabled);

                    if (ajaxActive === 0 && (hasResp || isStarted || btnDisabled)) {
                        return {
                            done: true,
                            responsavel: nm ? nm.value.trim() : (resp ? resp.value : ''),
                            situacao: sit ? sit.value : ''
                        };
                    }
                    return null;
                """)

            res = self._wait_for_condition(_check_attendance_done, timeout=20, interval=0.5, desc='confirmacao de atendimento')
            self._click_dialog_confirm()
            time.sleep(1.5)

            if res and isinstance(res, dict):
                resp_name = res.get('responsavel', '')
                self._log(f'Atendimento iniciado com sucesso! Chamado atribuido a: {resp_name or "Usuario logado"}')

            if fechar_chamado:
                self._log("Opcao 'Fechar chamados' ativada: realizando encerramento do chamado...")
                self.close_chamado_in_window(service_name=service_name, solucao_texto=solucao_texto)

            btn_started = True
        else:
            self._log('AVISO: btnStart nao encontrado na tela do chamado')

        self._log('Fechando janelas do chamado e formulario...')
        for h in list(self.driver.window_handles):
            if h != self.main_handle:
                try:
                    self.driver.switch_to.window(h)
                    self.driver.close()
                except Exception:
                    pass

        self.driver.switch_to.window(self.main_handle)
        self.form_handle = None
        return self.last_cdchamado or True

    def close_chamado_in_window(self, service_name='', solucao_texto='realizado conforme solicitado'):
        self._log('Processando encerramento do chamado...')
        already_closed = self.driver.execute_script("""
            var sit = document.getElementById('cdsituacao');
            var btnReabrir = document.getElementById('btnNextStatus');
            var isClosed = (sit && (sit.value === '7' || sit.value === 7)) ||
                           (btnReabrir && (btnReabrir.innerText || '').toLowerCase().includes('reabrir'));
            return isClosed;
        """)
        if already_closed:
            self._log('Chamado já está encerrado.')
            return True

        self._wait_for_condition(
            lambda: self.driver.execute_script("var s = document.getElementById('cdtipoacompanhamento'); return s && s.options && s.options.length > 1;"),
            timeout=15,
            interval=0.5,
            desc='cdtipoacompanhamento options ready'
        )

        fill_res = None
        try:
            fill_res = self.driver.execute_script("""
                var svcName = (arguments[0] || '').toLowerCase();
                var descText = arguments[1] || 'realizado conforme solicitado';
                if (!svcName) {
                    var elSvc = document.getElementById('nmservico') || 
                                document.getElementById('nmservicosolicitacao') || 
                                document.getElementById('nmtitulochamado');
                    if (elSvc && elSvc.value) svcName = elSvc.value.toLowerCase();
                }

                var targetKeyword = 'instala';
                if (svcName.indexOf('configura') !== -1 || svcName.indexOf('config') !== -1) {
                    targetKeyword = 'configura';
                }

                var sel = document.getElementById('cdtipoacompanhamento');
                var chosenVal = null;
                var chosenText = null;
                if (sel && sel.options) {
                    for (var i = 0; i < sel.options.length; i++) {
                        var opt = sel.options[i];
                        var optText = (opt.text || '').toLowerCase().normalize("NFD").replace(/[\\u0300-\\u036f]/g, "");
                        if (optText.indexOf(targetKeyword) !== -1) {
                            chosenVal = opt.value;
                            chosenText = opt.text;
                            break;
                        }
                    }
                    if (!chosenVal) {
                        for (var i = 0; i < sel.options.length; i++) {
                            var opt = sel.options[i];
                            var optText = (opt.text || '').toLowerCase().normalize("NFD").replace(/[\\u0300-\\u036f]/g, "");
                            if (optText.indexOf('instala') !== -1) {
                                chosenVal = opt.value;
                                chosenText = opt.text;
                                break;
                            }
                        }
                    }
                    if (!chosenVal) {
                        for (var i = 0; i < sel.options.length; i++) {
                            if (sel.options[i].value === '22' || sel.options[i].value === '4') {
                                chosenVal = sel.options[i].value;
                                chosenText = sel.options[i].text;
                                break;
                            }
                        }
                    }
                    if (!chosenVal && sel.options.length > 1) {
                        chosenVal = sel.options[1].value;
                        chosenText = sel.options[1].text;
                    }

                    if (chosenVal) {
                        sel.value = chosenVal;
                        sel.dispatchEvent(new Event('change', { bubbles: true }));
                    }
                }

                var txtAcomp = document.getElementById('dsacompanhamento');
                if (txtAcomp) {
                    txtAcomp.value = descText;
                    txtAcomp.dispatchEvent(new Event('input', { bubbles: true }));
                    txtAcomp.dispatchEvent(new Event('change', { bubbles: true }));
                }

                var ac = document.getElementById('dsacaocorretiva');
                if (ac) {
                    ac.value = descText;
                    ac.dispatchEvent(new Event('change', { bubbles: true }));
                }

                var sol = document.getElementById('cdtiposolucao');
                if (sol && sol.tagName === 'SELECT' && sol.selectedIndex <= 0 && sol.options.length > 1) {
                    sol.selectedIndex = 1;
                    sol.dispatchEvent(new Event('change', { bubbles: true }));
                }
                var meio = document.getElementById('cdmeiosolucao');
                if (meio && meio.tagName === 'SELECT' && meio.selectedIndex <= 0 && meio.options.length > 1) {
                    meio.selectedIndex = 1;
                    meio.dispatchEvent(new Event('change', { bubbles: true }));
                }

                return {
                    chosenText: chosenText,
                    chosenVal: chosenVal,
                    targetKeyword: targetKeyword,
                    descSet: txtAcomp ? txtAcomp.value : null
                };
            """, service_name, solucao_texto)
        except Exception as e:
            self._log(f'Aviso ao preencher acompanhamento: {e}')

        if fill_res:
            self._log(f"Acompanhamento definido: '{fill_res.get('chosenText')}' (ID {fill_res.get('chosenVal')}), Descrição: '{fill_res.get('descSet')}'")

        btn_present = self._wait_for_condition(
            lambda: self.driver.execute_script("return !!document.getElementById('btnClose');"),
            timeout=15,
            desc='btnClose present'
        )
        if not btn_present:
            self._log('AVISO: Botao Encerrar (btnClose) nao encontrado.')
            return False

        self.driver.execute_script("""
            var b = document.getElementById('btnClose');
            if (b) {
                b.disabled = false;
                b.removeAttribute('disabled');
                if (typeof checkScreenData === 'function' && typeof verifyCloseChamado === 'function') {
                    checkScreenData(verifyCloseChamado);
                } else if (typeof verifyCloseChamado === 'function') {
                    verifyCloseChamado();
                } else if (typeof closeChamado === 'function') {
                    closeChamado();
                } else {
                    b.click();
                }
            }
        """)
        time.sleep(1.0)

        has_manual = self.driver.execute_script("""
            var w = document.getElementById('divPrevisaoManualTermino');
            return w && w.style.display !== 'none';
        """)
        if has_manual:
            self._log('Janela de previsao manual detectada, confirmando...')
            self.driver.execute_script("""
                if (typeof proceedClose === 'function') proceedClose();
            """)
            time.sleep(1.0)

        for _ in range(10):
            d_text = self._detect_dialog()
            if d_text:
                self._log(f'Confirmando dialogo: {d_text[:100]}...')
                self._click_dialog_confirm()
                time.sleep(0.5)
            else:
                break

        def _check_closed():
            return self.driver.execute_script("""
                var ajaxActive = 0;
                if (typeof Ajax !== 'undefined' && Ajax.activeRequestCount) ajaxActive += Ajax.activeRequestCount;
                if (typeof jQuery !== 'undefined' && jQuery.active) ajaxActive += jQuery.active;
                if (typeof hasActiveRequest === 'function' && hasActiveRequest()) ajaxActive += 1;

                var sit = document.getElementById('cdsituacao');
                var isClosed = sit && (sit.value === '7' || sit.value === 7);
                var btnReabrir = document.getElementById('btnNextStatus');
                var hasReabrir = btnReabrir && (btnReabrir.innerText || '').toLowerCase().includes('reabrir');

                if (ajaxActive === 0 && (isClosed || hasReabrir)) {
                    return { closed: true, situacao: sit ? sit.value : '7' };
                }
                return null;
            """)

        res = self._wait_for_condition(_check_closed, timeout=20, interval=0.5, desc='confirmacao de encerramento')
        self._click_dialog_confirm()
        time.sleep(1.0)

        if res:
            self._log('Chamado ENCERRADO com sucesso!')
            return True

        self._log('AVISO: Encerramento processado, prosseguindo...')
        return False

    def close_existing_chamado(self, cdchamado, service_name=''):
        self._log(f'Abrindo chamado existente {cdchamado}...')
        url = f'{URL_BASE}/html/hd/hdchamado/cadastro_chamado.php?cdchamado={cdchamado}'
        self.driver.get(url)

        self._wait_for_condition(
            lambda: self.driver.execute_script("return document.readyState === 'complete';"),
            timeout=15,
            desc='chamado page ready'
        )
        time.sleep(1.5)

        is_already_closed = self.driver.execute_script("""
            var sit = document.getElementById('cdsituacao');
            var btnReabrir = document.getElementById('btnNextStatus');
            return (sit && (sit.value === '7' || sit.value === 7)) ||
                   (btnReabrir && (btnReabrir.innerText || '').toLowerCase().includes('reabrir'));
        """)
        if is_already_closed:
            self._log(f'Chamado {cdchamado} já está encerrado.')
            return True

        has_start = self.driver.execute_script("""
            var b = document.getElementById('btnStart');
            return b && !b.disabled && (b.innerText || '').toLowerCase().includes('iniciar');
        """)
        if has_start:
            self._log(f'Iniciando atendimento do chamado {cdchamado}...')
            self.driver.execute_script("""
                var b = document.getElementById('btnStart');
                if (b && !b.disabled) {
                    b.click();
                } else if (typeof checkScreenData === 'function') {
                    checkScreenData(function(){ insertAcompanhamento(undefined, undefined, 1); });
                }
            """)
            time.sleep(1.5)
            self._click_dialog_confirm()

            def _check_attendance_done():
                return self.driver.execute_script("""
                    var ajaxActive = 0;
                    if (typeof Ajax !== 'undefined' && Ajax.activeRequestCount) ajaxActive += Ajax.activeRequestCount;
                    if (typeof jQuery !== 'undefined' && jQuery.active) ajaxActive += jQuery.active;
                    if (typeof hasActiveRequest === 'function' && hasActiveRequest()) ajaxActive += 1;

                    var b = document.getElementById('btnStart');
                    var resp = document.getElementById('cdresponsavel');
                    var nm = document.getElementById('nmresponsavel');
                    var sit = document.getElementById('cdsituacao');

                    var hasResp = (resp && resp.value && resp.value.trim() !== '') || (nm && nm.value && nm.value.trim() !== '');
                    var isStarted = (sit && (sit.value === '3' || sit.value === '7'));
                    var btnDisabled = (!b || b.disabled);

                    if (ajaxActive === 0 && (hasResp || isStarted || btnDisabled)) {
                        return true;
                    }
                    return null;
                """)

            self._wait_for_condition(_check_attendance_done, timeout=15, interval=0.5, desc='confirmacao de atendimento')
            self._click_dialog_confirm()
            time.sleep(1.0)

        return self.close_chamado_in_window(service_name=service_name)

    def _reload_root_services(self, contact_id):
        self.driver.switch_to.default_content()
        if 'login' in self.driver.current_url.lower() or not self.driver.find_elements(By.ID, 'framePrincipal'):
            self._log('Sessao desconectada no reload, relogando...')
            self.login()
            self.menu_navigate()
            self.set_contact_and_load_services(contact_id)
            return

        self.driver.execute_script("""
            var f = document.getElementById('framePrincipal');
            if (f) {
                f.contentWindow.hasGatewayServicoBefore = false;
                f.contentWindow.hasGatewayServicoAfter = false;
                f.contentWindow.location.reload();
            }
        """)
        time.sleep(2.5)
        iframe = self.driver.find_element(By.ID, 'framePrincipal')
        self.driver.switch_to.frame(iframe)
        self.set_contact_and_load_services(contact_id)

    def create_chamado(self, service_path, school_value, titulo, descricao, tipo='2', cre_value='6', contact_id='261', fechar_chamado=False, service_name='', solucao_texto='realizado conforme solicitado'):
        leaf_cd = service_path[-1]
        self.set_contact_and_load_services(contact_id)
        self.click_service_path(service_path)
        self.open_form_for_leaf(leaf_cd)
        self.fill_form(tipo, cre_value, school_value, titulo, descricao)
        self.submit_and_confirm(fechar_chamado=fechar_chamado, service_name=service_name, solucao_texto=solucao_texto)
        self.driver.switch_to.window(self.main_handle)
        self.driver.switch_to.default_content()
        try:
            iframe = self.driver.find_element(By.ID, 'framePrincipal')
            self.driver.switch_to.frame(iframe)
        except Exception:
            pass

    def create_multiple(self, count, service_path, school_value, titulo, descricao, tipo='2', cre_value='6', contact_id='261', parallel=False, max_workers=2, fechar_chamado=False, service_name=''):
        if parallel and count > 1:
            return self._create_multiple_parallel(count, service_path, school_value, titulo, descricao, tipo, cre_value, contact_id, max_workers=max_workers, fechar_chamado=fechar_chamado, service_name=service_name)
        return self._create_multiple_sequential(count, service_path, school_value, titulo, descricao, tipo, cre_value, contact_id, fechar_chamado=fechar_chamado, service_name=service_name)

    def _create_multiple_sequential(self, count, service_path, school_value, titulo, descricao, tipo, cre_value, contact_id, fechar_chamado=False, service_name=''):
        self.start_browser()
        self.login()
        self.menu_navigate()
        self.set_contact_and_load_services(contact_id)

        completed = []
        failed = []
        leaf_cd = service_path[-1]

        for i in range(1, count + 1):
            chamado_titulo = f"{titulo} ({i}/{count})" if count > 1 else titulo
            self._log(f"\n--- Chamado {i}/{count} ---")
            try:
                if i > 1:
                    try:
                        self._reload_root_services(contact_id)
                    except Exception as e:
                        self._log(f"AVISO: reload servicos falhou: {e}, tentando re-navegar...")
                        try:
                            self.menu_navigate()
                            self.set_contact_and_load_services(contact_id)
                        except Exception as e2:
                            self._log(f"Falha na recuperacao do menu: {e2}")

                self.click_service_path(service_path)
                self.open_form_for_leaf(leaf_cd)
                self.fill_form(tipo, cre_value, school_value, chamado_titulo, descricao)
                self.submit_and_confirm(fechar_chamado=fechar_chamado, service_name=service_name)
                action_str = "aberto e encerrado com sucesso" if fechar_chamado else "concluido"
                self._log(f"Chamado {i} {action_str}!")
                completed.append(i)
                if self.progress:
                    self.progress(f"_PROGRESS:{len(completed)}:{count}")
            except Exception as e:
                self._log(f"Chamado {i} FALHOU: {e}")
                failed.append(i)
                if self.driver:
                    for h in list(self.driver.window_handles):
                        if h != self.main_handle:
                            try:
                                self.driver.switch_to.window(h)
                                self.driver.close()
                            except Exception:
                                pass
                    try:
                        self.driver.switch_to.window(self.main_handle)
                    except Exception:
                        pass

        success = len(completed)
        action_res = "criado(s) e encerrado(s)" if fechar_chamado else "criado(s)"
        self._log(f"\n*** TOTAL: {success}/{count} chamado(s) {action_res} com sucesso! ***")
        if failed:
            self._log(f"Chamados que falharam: {failed}")
            raise RuntimeError(f"{len(failed)} chamado(s) falharam: {failed}")
        return success

    def _create_multiple_parallel(self, count, service_path, school_value, titulo, descricao, tipo, cre_value, contact_id, max_workers=2, fechar_chamado=False, service_name=''):
        n_workers = min(count, max_workers)
        action_desc = "abertura e encerramento" if fechar_chamado else "abertura"
        self._log(f"Iniciando {action_desc} de {count} chamado(s) com {n_workers} robô(s) simultâneo(s)...")

        driver_path = None
        try:
            driver_path = EdgeChromiumDriverManager().install()
        except Exception as e:
            self._log(f"Aviso ao instalar driver: {e}")

        work_queue = queue.Queue()
        for i in range(1, count + 1):
            work_queue.put(i)

        completed = []
        failed = []
        lock = threading.Lock()

        def worker_task(wid):
            worker_profile = tempfile.mkdtemp(prefix=f"sf_worker_{wid}_")
            wname = f"[Robô {wid}]"
            worker = QualitorAutomation(
                usuario=self.usuario,
                senha=self.senha,
                headless=self.headless,
                output_dir=self.output_dir,
                progress_callback=self.progress,
                user_data_dir=worker_profile,
                driver_path=driver_path,
                worker_name=wname
            )
            try:
                worker._log("Iniciando navegador e realizando login...")
                worker.start_browser()
                worker.login()
                worker.menu_navigate()
                worker.set_contact_and_load_services(contact_id)
                worker._log("Pronto para processar chamados.")
                first_chamado = True

                while True:
                    try:
                        i = work_queue.get_nowait()
                    except queue.Empty:
                        break

                    try:
                        if not first_chamado:
                            try:
                                worker._reload_root_services(contact_id)
                            except Exception as e:
                                worker._log(f"Aviso reload: {e}, tentando re-navegar...")
                                worker.menu_navigate()
                                worker.set_contact_and_load_services(contact_id)

                        item_titulo = f"{titulo} ({i}/{count})" if count > 1 else titulo
                        worker._log(f"Iniciando Chamado {i}/{count}...")
                        leaf_cd = service_path[-1]
                        worker.click_service_path(service_path)
                        worker.open_form_for_leaf(leaf_cd)
                        worker.fill_form(tipo, cre_value, school_value, item_titulo, descricao)
                        worker.submit_and_confirm(fechar_chamado=fechar_chamado, service_name=service_name)

                        with lock:
                            completed.append(i)
                            if self.progress:
                                self.progress(f"_PROGRESS:{len(completed)}:{count}")
                        action_res = "aberto e encerrado com sucesso!" if fechar_chamado else "aberto e atribuído com sucesso!"
                        worker._log(f"Chamado {i}/{count} {action_res}")

                    except Exception as e:
                        worker._log(f"Chamado {i}/{count} FALHOU: {e}")
                        with lock:
                            failed.append(i)
                        if worker.driver:
                            for h in list(worker.driver.window_handles):
                                if h != worker.main_handle:
                                    try:
                                        worker.driver.switch_to.window(h)
                                        worker.driver.close()
                                    except Exception:
                                        pass
                            try:
                                worker.driver.switch_to.window(worker.main_handle)
                            except Exception:
                                pass
                    finally:
                        first_chamado = False
            except Exception as e:
                worker._log(f"Exceção no robô: {e}")
            finally:
                try:
                    worker.close()
                except Exception:
                    pass
                try:
                    shutil.rmtree(worker_profile, ignore_errors=True)
                except Exception:
                    pass

        with ThreadPoolExecutor(max_workers=n_workers) as executor:
            futures = [executor.submit(worker_task, wid) for wid in range(1, n_workers + 1)]
            for f in as_completed(futures):
                try:
                    f.result()
                except Exception as e:
                    self._log(f"Exceção no robô: {e}")

        success = len(completed)
        action_res = "criado(s) e encerrado(s)" if fechar_chamado else "criado(s)"
        self._log(f"\n*** TOTAL: {success}/{count} chamado(s) {action_res} com sucesso! ***")
        if failed:
            self._log(f"Chamados que falharam: {failed}")
            raise RuntimeError(f"{len(failed)} chamado(s) falharam: {failed}")
        return success

    def close_multiple_chamados(self, chamados_list, parallel=False, max_workers=2):
        if parallel and len(chamados_list) > 1:
            return self._close_multiple_parallel(chamados_list, max_workers=max_workers)
        return self._close_multiple_sequential(chamados_list)

    def _close_multiple_sequential(self, chamados_list):
        count = len(chamados_list)
        self._log(f"Iniciando encerramento sequencial de {count} chamado(s)...")
        self.start_browser()
        self.login()

        completed = []
        failed = []

        for idx, cd in enumerate(chamados_list, 1):
            self._log(f"\n--- Fechando Chamado {idx}/{count} (ID {cd}) ---")
            try:
                self.close_existing_chamado(cd)
                completed.append(cd)
                if self.progress:
                    self.progress(f"_PROGRESS:{len(completed)}:{count}")
            except Exception as e:
                self._log(f"Chamado {cd} FALHOU ao encerrar: {e}")
                failed.append(cd)

        success = len(completed)
        self._log(f"\n*** TOTAL: {success}/{count} chamado(s) encerrado(s) com sucesso! ***")
        if failed:
            self._log(f"Chamados que falharam: {failed}")
            raise RuntimeError(f"{len(failed)} chamado(s) falharam ao encerrar: {failed}")
        return success

    def _close_multiple_parallel(self, chamados_list, max_workers=2):
        count = len(chamados_list)
        n_workers = min(count, max_workers)
        self._log(f"Iniciando encerramento de {count} chamado(s) com {n_workers} robô(s)...")

        driver_path = None
        try:
            driver_path = EdgeChromiumDriverManager().install()
        except Exception as e:
            self._log(f"Aviso ao instalar driver: {e}")

        work_queue = queue.Queue()
        for cd in chamados_list:
            work_queue.put(cd)

        completed = []
        failed = []
        lock = threading.Lock()

        def worker_task(wid):
            worker_profile = tempfile.mkdtemp(prefix=f"sf_close_worker_{wid}_")
            wname = f"[Robô {wid}]"
            worker = QualitorAutomation(
                usuario=self.usuario,
                senha=self.senha,
                headless=self.headless,
                output_dir=self.output_dir,
                progress_callback=self.progress,
                user_data_dir=worker_profile,
                driver_path=driver_path,
                worker_name=wname
            )
            try:
                worker.start_browser()
                worker.login()
                while True:
                    try:
                        cd = work_queue.get_nowait()
                    except queue.Empty:
                        break

                    try:
                        worker._log(f"Encerrando chamado {cd}...")
                        worker.close_existing_chamado(cd)
                        with lock:
                            completed.append(cd)
                            if self.progress:
                                self.progress(f"_PROGRESS:{len(completed)}:{count}")
                    except Exception as e:
                        worker._log(f"Falha ao encerrar chamado {cd}: {e}")
                        with lock:
                            failed.append(cd)
            except Exception as e:
                worker._log(f"Exceção no robô de encerramento: {e}")
            finally:
                try:
                    worker.close()
                except Exception:
                    pass
                try:
                    shutil.rmtree(worker_profile, ignore_errors=True)
                except Exception:
                    pass

        with ThreadPoolExecutor(max_workers=n_workers) as executor:
            futures = [executor.submit(worker_task, wid) for wid in range(1, n_workers + 1)]
            for f in as_completed(futures):
                try:
                    f.result()
                except Exception as e:
                    self._log(f"Exceção no robô de encerramento: {e}")

        success = len(completed)
        self._log(f"\n*** TOTAL: {success}/{count} chamado(s) encerrado(s) com sucesso! ***")
        if failed:
            self._log(f"Chamados que falharam ao encerrar: {failed}")
            raise RuntimeError(f"{len(failed)} chamado(s) falharam ao encerrar: {failed}")
        return success
