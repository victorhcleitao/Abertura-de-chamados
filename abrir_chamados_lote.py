import os
import sys
import json
import time
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from qualitor_automation import QualitorAutomation
from cres_list import CRES
from departamentos_data import DEPARTAMENTOS_POR_CRE
from service_tree import SERVICE_TREE

# 12 Setores da 06ª CRE com 06.00.000
SETORES_06 = [
    {'t': '06.00.000 / Almoxarifado', 'v': '779'},
    {'t': '06.00.000 / Fonoaudiologia', 'v': '780'},
    {'t': '06.00.000 / Gabinete', 'v': '781'},
    {'t': '06.00.000 / GAD - Gerência De Administração', 'v': '782'},
    {'t': '06.00.000 / GAIR - Gerência de Articulação e Integração Regional', 'v': '786'},
    {'t': '06.00.000 / GED - Gerência de Educação', 'v': '783'},
    {'t': '06.00.000 / GIN - Gerência de Infraestrutura', 'v': '784'},
    {'t': '06.00.000 / GOP - Gerência de Operações', 'v': '1913'},
    {'t': '06.00.000 / GRH - Gerência de Recursos Humanos', 'v': '785'},
    {'t': '06.00.000 / NIT - Núcleo de Inovação e Tecnologia', 'v': '778'},
    {'t': '06.00.000 / Ouvidoria', 'v': '787'},
    {'t': '06.00.000 / Protocolo', 'v': '788'}
]

# Serviços solicitados pelo usuário
SERVICOS = [
    {
        'tipo_nome': 'Mapeamento de rede',
        'path': [8, 75],              # Rede (8) -> Rede Local (75)
        'service_name': 'Rede Local',
        'titulo': 'Mapeamento de pasta de rede',
        'desc': 'Mapeamento de pasta de rede'
    },
    {
        'tipo_nome': 'Configuração de scanner',
        'path': [16, 156],            # Software (16) -> Scanner (156)
        'service_name': 'Scanner',
        'titulo': 'Configuração de scanner',
        'desc': 'Configuração de scanner'
    }
]

PROGRESS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'progresso_80_chamados.json')

def load_progress():
    if os.path.exists(PROGRESS_FILE):
        try:
            with open(PROGRESS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {'completed': [], 'failed': []}

def save_progress(data):
    try:
        with open(PROGRESS_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Erro ao salvar progresso: {e}")

def gerar_plano_80():
    plano = []
    total = 80
    n_setores = len(SETORES_06)
    n_servicos = len(SERVICOS)

    for i in range(total):
        setor = SETORES_06[i % n_setores]
        servico = SERVICOS[i % n_servicos]
        plano.append({
            'index': i + 1,
            'setor_nome': setor['t'],
            'setor_valor': setor['v'],
            'servico_nome': servico['service_name'],
            'servico_path': servico['path'],
            'titulo': servico['titulo'],
            'desc': servico['desc'],
            'tipo': '2', # Requisicao
            'cre': '6',
            'contact_id': '261',
            'fechar_chamado': True,
            'solucao_texto': 'realizado conforme solicitado'
        })
    return plano

def executar_lote(usuario, senha, limit=80, headless=False):
    plano = gerar_plano_80()[:limit]
    progresso = load_progress()
    concluidos_indices = set(item['index'] for item in progresso.get('completed', []))

    print(f"==================================================")
    print(f" INICIANDO PROCESSAMENTO DE {len(plano)} CHAMADOS")
    print(f" Já concluídos anteriormente: {len(concluidos_indices)}")
    print(f" Abertura e Encerramento automático: SIM ('realizado conforme solicitado')")
    print(f"==================================================")

    automation = QualitorAutomation(
        usuario=usuario,
        senha=senha,
        headless=headless
    )

    try:
        print("\n[1/3] Iniciando navegador Edge...")
        automation.start_browser()
        print("[2/3] Efetuando login no Qualitor SME...")
        automation.login()
        print("[3/3] Navegando até 'Nova requisição de serviço'...")
        automation.menu_navigate()
        automation.set_contact_and_load_services('261')
        print("Login e catálogo inicializados com sucesso!\n")
    except Exception as e:
        print(f"\nERRO CRÍTICO na inicialização/login: {e}")
        automation.close()
        sys.exit(1)

    for item in plano:
        idx = item['index']
        if idx in concluidos_indices:
            print(f"[*] Chamado {idx}/{len(plano)} já foi concluído anteriormente. Pulando.")
            continue

        print(f"\n--------------------------------------------------")
        print(f"==> Processando Chamado {idx}/{len(plano)}")
        print(f"    Setor: {item['setor_nome']} (v={item['setor_valor']})")
        print(f"    Serviço: {item['servico_nome']} (path={item['servico_path']})")
        print(f"    Título: {item['titulo']}")
        print(f"    Tipo: Requisição | Encerrar: Sim ('{item['solucao_texto']}')")
        print(f"--------------------------------------------------")

        sucesso = False
        tentativas = 0
        ultimo_erro = None

        while tentativas < 2 and not sucesso:
            tentativas += 1
            try:
                # Recarrega a árvore para a raiz para o próximo chamado
                if idx > 1 or tentativas > 1:
                    try:
                        automation._reload_root_services('261')
                    except Exception as re_err:
                        print(f"Aviso no reload de servicos ({re_err}). Re-navegando menu...")
                        automation.menu_navigate()
                        automation.set_contact_and_load_services('261')

                # 1. Clicar no caminho do servico
                automation.click_service_path(item['servico_path'])

                # 2. Abrir formulario
                leaf_cd = item['servico_path'][-1]
                automation.open_form_for_leaf(leaf_cd)

                # 3. Preencher formulario
                automation.fill_form(
                    tipo=item['tipo'],
                    cre_value=item['cre'],
                    school_value=item['setor_valor'],
                    titulo=item['titulo'],
                    descricao=item['desc']
                )

                # 4. Submeter e encerrar chamado
                cd_res = automation.submit_and_confirm(
                    fechar_chamado=item['fechar_chamado'],
                    service_name=item['servico_nome'],
                    solucao_texto=item['solucao_texto']
                )

                # Retornar ao iframe principal
                automation.driver.switch_to.window(automation.main_handle)
                automation.driver.switch_to.default_content()
                try:
                    iframe = automation.driver.find_element("id", "framePrincipal")
                    automation.driver.switch_to.frame(iframe)
                except Exception:
                    pass

                sucesso = True
                cd_str = f"REQ-{cd_res}" if str(cd_res).isdigit() else str(cd_res)
                print(f"[OK] Chamado {idx}/{len(plano)} ({cd_str}) aberto e encerrado com sucesso!")
                progresso['completed'].append({
                    'index': idx,
                    'cdchamado': cd_str,
                    'setor': item['setor_nome'],
                    'servico': item['servico_nome'],
                    'titulo': item['titulo'],
                    'timestamp': time.strftime('%Y-%m-%d %H:%M:%S')
                })
                save_progress(progresso)

            except Exception as e:
                ultimo_erro = str(e)
                print(f"[FALHA] Tentativa {tentativas} do chamado {idx} falhou: {e}")
                time.sleep(2)
                # Limpar janelas extras se houver
                try:
                    for h in list(automation.driver.window_handles):
                        if h != automation.main_handle:
                            automation.driver.switch_to.window(h)
                            automation.driver.close()
                    automation.driver.switch_to.window(automation.main_handle)
                except Exception:
                    pass

        if not sucesso:
            print(f"[ERRO DEFINITIVO] Chamado {idx} falhou após {tentativas} tentativas: {ultimo_erro}")
            progresso['failed'].append({
                'index': idx,
                'erro': ultimo_erro,
                'setor': item['setor_nome'],
                'servico': item['servico_nome'],
                'timestamp': time.strftime('%Y-%m-%d %H:%M:%S')
            })
            save_progress(progresso)

    automation.close()
    print("\n==================================================")
    print(f" PROCESSAMENTO FINALIZADO!")
    print(f" Concluídos com sucesso: {len(progresso['completed'])}/{len(plano)}")
    print(f" Falhas: {len(progresso['failed'])}")
    print(f"==================================================")

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Abertura em lote de chamados no Qualitor SME")
    parser.add_argument('--limit', type=int, default=80, help="Quantidade de chamados a processar (padrão: 80)")
    parser.add_argument('--headless', action='store_true', help="Executar em modo headless (sem janela visível)")
    parser.add_argument('--user', default='victor.leitao@netcenter.com.br', help="Usuário Qualitor")
    parser.add_argument('--password', default='VicLei@2024', help="Senha Qualitor")
    args = parser.parse_args()

    executar_lote(
        usuario=args.user,
        senha=args.password,
        limit=args.limit,
        headless=args.headless
    )
