"""Run the limited DeepSeek academic demonstration on a temporary synthetic ledger."""
import argparse
import datetime as dt
import tempfile
from decimal import Decimal
from pathlib import Path
from agent.academic import LocalAgent
from agent.providers import ProviderFactory
from benchmarks.synthetic_deepseek import SyntheticDeepSeek
from resources.cost_guard import CostGuard
from web.app import create_server


def main():
 parser=argparse.ArgumentParser(description='Timi Lab aislado: datos sintéticos y DeepSeek')
 parser.add_argument('--port',type=int,default=8765)
 args=parser.parse_args()
 with tempfile.TemporaryDirectory(prefix='timi-lab-sintetico-') as folder:
  root=Path(folder)
  server,state=create_server(root/'demo.sqlite3',port=args.port,oauth_config_path=root/'sin-google.json')
  guard=CostGuard(root/'budget.sqlite3',daily_budget_usd=Decimal('0.05'),monthly_budget_usd=Decimal('0.05'))
  provider,_=ProviderFactory.build(guard)
  synthetic=SyntheticDeepSeek(provider)
  state.academic_agent=LocalAgent(state.academic_ledger,provider=synthetic,fixed_today=dt.date(2026,12,13))
  print(f'Timi Lab sintético en http://127.0.0.1:{server.server_port}/lab · P02 · sin datos personales',flush=True)
  try:server.serve_forever()
  except KeyboardInterrupt:pass
  finally:server.server_close()
if __name__=='__main__':main()
