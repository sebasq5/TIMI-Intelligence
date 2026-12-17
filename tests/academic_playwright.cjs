const { chromium } = require(process.env.FINEX_PLAYWRIGHT_MODULE || 'playwright');
(async () => {
  const browser = await chromium.launch({headless:true});
  const page = await browser.newPage({viewport:{width:1360,height:900}});
  await page.goto(process.env.FINEX_TEST_URL || 'http://127.0.0.1:8796/lab');
  await page.locator('#welcomeExploreBtn').click();
  await page.locator('[data-view=demo-config]').click();
  await page.locator('#modeSelect').selectOption('academic');
  await page.locator('[data-view=assistant]').click();
  if (await page.locator('#chatInput').count() !== 1) throw new Error('El panel no está disponible');
  if (process.argv.includes('--real')) {
    await page.locator('#chatInput').fill('Consulta mi saldo contable al 2026-12-13.');
    await page.locator('#chatSendBtn').click();
    await page.getByText('texto del modelo sin verificación', {exact:false}).waitFor({timeout:115000});
    const trace = await page.locator('#agentTrace').textContent();
    if (!trace.includes('saldo_contable_centavos')) throw new Error('Sin observación verificada');
  }
  if (process.argv.includes('--compound')) {
    await page.locator('#chatInput').fill('Consulta mi saldo al 2026-12-13 y agrega un resumen por categoría del 2026-12-01 al 2026-12-13.');
    await page.locator('#chatSendBtn').click();
    await page.getByText(/texto del modelo sin verificación/).waitFor({timeout:115000});
    const trace = await page.locator('#agentTrace').textContent();
    if (!trace.includes('saldo_contable_centavos') || !trace.includes('categorias_centavos')) {
      throw new Error('Faltan observaciones del caso compuesto');
    }
  }
  if (process.argv.includes('--write')) {
    await page.locator('#chatInput').fill('Registra un gasto de USD 12,34 en transporte el 2026-12-13.');
    await page.locator('#chatSendBtn').click();
    const proposal = page.getByRole('button', {name:/Confirmar registrar_movimiento/});
    await proposal.waitFor({timeout:115000});
    const label = await proposal.innerText();
    if (!label.includes('"centavos":1234') || !label.includes('2026-12-13')) throw new Error('Propuesta distinta de la esperada');
    await proposal.click();
    await page.getByText('Confirmación guardada en el libro académico.').waitFor();
    const trace = await page.locator('#agentTrace').textContent();
    if (!trace.includes('123766')) throw new Error('Saldo posterior incorrecto');
  }
  if (process.argv.includes('--real') || process.argv.includes('--write') || process.argv.includes('--compound')) {
    const entry = page.locator('#agentTrace details').last();
    await entry.evaluate(node => { node.open = true; });
    await page.locator('#agentActivity').scrollIntoViewIfNeeded();
  }
  await page.screenshot({path:process.argv.includes('--write') ? 'results/academic/confirmacion.png' : process.argv.includes('--compound') ? 'results/academic/compuesto.png' : process.argv.includes('--real') ? 'results/academic/panel.png' : 'results/academic/acceso_panel.png',fullPage:true});
  await browser.close();
})().catch(e => {console.error(e);process.exit(1);});
