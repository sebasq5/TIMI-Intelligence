"""Demostración independiente con datos ficticios y planificador simulado."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright
from gmail_integration.extractor import extract_from_email
from web.app import create_server


class DemoPlanner:
    name = 'simulado'
    model = 'demostración'

    def chat_decision(self, **kwargs):
        # Demo-only routing; the ordinary application keeps its configured provider.
        question = kwargs['user_payload']['solicitud'].lower()
        if any(word in question for word in ('hábito', 'habito', 'noche', 'horario', 'hormiga', 'suscrip', 'patrón', 'patron', 'recurrente')):
            tool = 'patrones_habitos'
        elif any(word in question for word in ('categoría', 'categoria', 'gasto más', 'gasto mas')):
            tool = 'gastos_por_rubro'
        else:
            tool = 'resumen_financiero'
        plan = {'action':'execute','calls':[{'name':tool,'arguments':{}}], 'refs':[], 'missing':[]}
        return SimpleNamespace(content=json.dumps(plan), input_miss_tokens=0, input_hit_tokens=0, output_tokens=0)


def main():
    parser = argparse.ArgumentParser(description='Abrir Timi con datos ficticios aislados')
    parser.add_argument('--headless',action='store_true')
    parser.add_argument('--smoke',action='store_true')
    parser.add_argument('--deepseek-real',action='store_true', help='Usar DeepSeek real para los casos sintéticos académicos registrados')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='timi-demo-') as folder, sync_playwright() as pw:
        root=Path(folder)
        # A nonexistent OAuth configuration prevents connecting a real mailbox.
        server,state=create_server(root/'demo.sqlite3',port=0,oauth_config_path=root/'sin-google.json')
        owner='demo@ejemplo.invalid'
        today=dt.datetime.now(ZoneInfo('America/Guayaquil')).date()
        time_values={}
        samples=[('Cafetería',250,12),('Cafetería',250,12),('Cafetería',250,12),('Transporte',1500,None),('Mercado',2000,None),('Mercado',2000,None),('Mercado',2000,None),('Librería',1900,None)]
        for i,(merchant,cents,hour) in enumerate(samples):
            day=today-dt.timedelta(days=i+1)
            msg=f'demo-{i}'
            item=extract_from_email(owner,msg,'notificaciones@pichincha.com','Compra aprobada',f'Compra aprobada el {day} por USD {cents/100:.2f} en Comercio: {merchant}.')
            state.sync_store.ingest_extracted([item])
            state.sync_store.review_transaction(owner,i+1,'CONFIRMED')
            if hour is not None:
                time_values[msg]=f'{day}T{hour:02}:15:00-05:00'
        state.ui.save(owner,'profile',{'name':'Demostración','done':True,'academic_demo':True})
        state.ui.save(owner,'operation_times',time_values)
        if args.deepseek_real:
            from decimal import Decimal
            from agent.academic import LocalAgent
            from agent.providers import ProviderFactory
            from benchmarks.synthetic_deepseek import SyntheticDeepSeek
            from resources.cost_guard import CostGuard
            guard=CostGuard(root/'demo_budget.sqlite3',daily_budget_usd=Decimal('0.05'),monthly_budget_usd=Decimal('0.05'))
            provider,_=ProviderFactory.build(guard)
            synthetic=SyntheticDeepSeek(provider)
            state.personal_agent.provider=provider
            state.personal_agent.fallback=provider
            state.academic_agent=LocalAgent(state.academic_ledger,provider=synthetic,fixed_today=dt.date(2026,12,13))
        else:
            state.personal_agent.provider=DemoPlanner()
            state.personal_agent.fallback=state.personal_agent.provider
        threading.Thread(target=server.serve_forever,daemon=True).start()
        url=f'http://127.0.0.1:{server.server_port}'
        executable=shutil.which('google-chrome') or None
        browser=pw.chromium.launch(executable_path=executable,headless=args.headless,args=['--no-sandbox'])
        try:
            context=browser.new_context(viewport={'width':1280,'height':850})
            context.add_cookies([{'name':'finex_personal_sid','value':state.issue_personal_cookie_session(owner),'url':url,'httpOnly':True,'sameSite':'Lax'}])
            page=context.new_page();page.goto(url);page.wait_for_selector('#demoNotice')
            if args.smoke:
                page.click('[data-view="analysis"]');page.get_by_text('CAFETERÍA',exact=True).first.wait_for(); assert page.evaluate('data.insights.time_count') == 3; page.get_by_text('¿Podría coincidir con tus almuerzos?',exact=False).first.wait_for();print('Demostración aislada: OK')
            else:
                print('Demostración ficticia abierta. Cierra el navegador para terminar.',flush=True)
                while not page.is_closed():
                    page.wait_for_timeout(500)
        finally:
            browser.close();server.shutdown();server.server_close()

if __name__=='__main__':
    main()
