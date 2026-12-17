"""Build a sanitized academic ZIP from the previously validated allowlisted archive."""
import hashlib,zipfile
from pathlib import Path

root=Path(__file__).resolve().parents[1]
base=root/'dist/Timi-1.0-academico-clasificacion-validada.zip'
target=root/'dist/Timi-1.0-academico-definitivo-v3.zip'
prefix='Timi-1.0-academico/'
if target.exists():raise RuntimeError('El ZIP definitivo ya existe; no se sobrescribe.')
with zipfile.ZipFile(base) as source:
 entries={x.filename[len(prefix):]:source.read(x) for x in source.infolist() if x.filename.startswith(prefix) and not x.is_dir() and not x.filename.endswith('/SHA256SUMS')}
# Overlay source and tests only. Databases, configuration, tokens and screenshots
# from the workspace are never discovered or included.
for folder in ('agent','contracts','finance','gmail_integration','resources','security','storage','verification','web','demo','tests'):
 for path in (root/folder).rglob('*'):
  if path.is_file() and not path.is_symlink() and path.suffix in ('.py','.js','.css','.html','.cjs') and '__pycache__' not in path.parts:
   entries[path.relative_to(root).as_posix()]=path.read_bytes()
for name in ('benchmarks/academic.py','benchmarks/synthetic_deepseek.py','benchmarks/academic_deepseek_isolated.py','benchmarks/academic_deepseek_holdout.py','requirements-academico.txt','start_finex_web.sh','VERSION','docs/DEMO_SCRIPT.md','docs/ENTREGA_ACADEMICA.md','docs/academic/RUBRICA.md','results/academic/timi_deepseek_privacidad/VALIDACION.md'):
 entries[name]=(root/name).read_bytes()
for name in ('P00.txt','P01.txt','P02.txt','model_config.json'):
 entries['docs/academic/'+name]=(root/'docs/academic'/name).read_bytes()
for folder in ('timi_p02_deepseek_20261217','timi_p02_cierre_20261217','timi_entidades_20261217'):
 for path in (root/'results/academic'/folder).glob('*'):
  if path.is_file() and path.suffix in ('.json','.jsonl','.md','.log','.txt'):
   entries[path.relative_to(root).as_posix()]=path.read_bytes()
entries['README.md']=('# Timi 1.0 académico\n\nLaboratorio sintético con DeepSeek. Véase `docs/ENTREGA_ACADEMICA.md` para instalación, inicio y límites. La aplicación personal y la migración bancaria no están aprobadas para producción.\n').encode()
entries['docs/EXECUTION_PROGRESS.md']=('# Estado de la entrega\n\nGO académico acotado al laboratorio sintético aislado; NO-GO producción. DeepSeek es el único proveedor. P02 logró 15/15 en una serie oficial sintética y 3/4 en pruebas adicionales. Consulte `results/academic/timi_p02_cierre_20261217/INFORME.md` para las condiciones y limitaciones. No se incluyen datos personales.\n').encode()
# Reject any unexpected private artifact name, and detect known credential formats.
for name,data in entries.items():
 low=name.lower()
 if low.startswith(('data/','dist/')) or 'oauth_tokens/' in low or low.endswith(('.sqlite','.sqlite3','.db','.pem','.key','.token')) or (low.endswith('.env') and low!='.env.example'):
  raise RuntimeError('El paquete contiene un artefacto prohibido: '+name)
 if b'-----BEGIN PRIVATE KEY-----' in data or b'-----BEGIN RSA PRIVATE KEY-----' in data:
  raise RuntimeError('El paquete contiene material de clave: '+name)
manifest=''.join(f'{hashlib.sha256(data).hexdigest()}  {name}\n' for name,data in sorted(entries.items()))
with zipfile.ZipFile(target,'x',zipfile.ZIP_DEFLATED) as archive:
 for name,data in sorted(entries.items()):archive.writestr(prefix+name,data)
 archive.writestr(prefix+'SHA256SUMS',manifest)
with zipfile.ZipFile(target) as archive:
 if archive.testzip():raise RuntimeError('Archivo dañado')
 for name,data in entries.items():
  if archive.read(prefix+name)!=data:raise RuntimeError('No coincide: '+name)
print(target,hashlib.sha256(target.read_bytes()).hexdigest(),len(entries),'archivos')
