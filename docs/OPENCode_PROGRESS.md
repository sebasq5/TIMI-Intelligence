# FINEX — OpenCode Progress Log

**Reference Version:** v1.1.0  
**Started:** 2026-12-16  
**Current Phase:** 1 - Financial Engine (in progress)

---

## Phase 0: Recovery & Inspection ✓

- [x] Git status checked: 9 modified files, 3 untracked files
- [x] Git log reviewed: 3 commits (v1.1.0, v1.0.1, v1.0.0)
- [x] Documentation reviewed: EXECUTION_PROGRESS.md, ACADEMIC docs, etc.
- [x] Core modules inspected: canonical.py, personal_intelligence.py, sqlite_store.py, statement_verifier.py, sync_store.py, web/app.py, web/static/*
- [x] Backup created: ../FINEX-Personal-Ready-backup-20261216-*
- [x] Tests pass: 2/2 canonical tests, 40/40 acceptance benchmark (100%)
- [x] Progress log created

---

## Phase 1: Financial Engine — Critical Priority

### Issues Found:

**Database Analysis (personal_imported.sqlite3):**
- **382 zero-amount rows** in `statement_movements` (task mentions 333 - close match)
- **369 of those have balance changes** - amounts embedded in descriptions not extracted
- **8 bank statements** with header vs extracted discrepancies
- **0 movements with negative signed_cents** - ALL debits misclassified as credits!
- **Debit keyword matching fails** for descriptions like "CONSUMO TD INT", "RETENCION IVASD", "IMPUESTO ISD", "TRANSFERENCIA INTERBANCARIA ENVIADA"

### Root Cause:
The `_extract_movements()` function in `statement_verifier.py`:
1. Only extracts amounts from separate "amount column" (via `money_tok` regex on split columns)
2. Many Banco Pichincha statements embed the amount at the END of the description (e.g., "CONSUMO TD INT DLC* UBER EATS SA 8.76")
3. Debit/credit determination uses only keywords in description, not running balance
4. Running balance is available but not used to infer transaction direction

### Fix Plan:
1. **Enhance `_extract_movements()`** to:
   - Extract amount from end of description when no separate amount column found
   - Use running balance delta to determine debit/credit (more reliable)
   - Fall back to keyword matching only when balance unavailable
2. **Re-parse all 8 statements** with fixed extractor
3. **Verify header totals match** extracted movements
4. **Update canonical view** and re-run tests

---

### Progress:

- [ ] Fix `_extract_movements()` in `statement_verifier.py`
- [ ] Re-parse all 8 bank statements
- [ ] Verify header vs extracted totals match
- [ ] Check 6 income movements with $28 difference
- [ ] Verify no duplicate movements
- [ ] Check classification improvements
- [ ] Dashboard vs Assistant consistency
- [ ] Temporal period fixes

---

## Phase 2: Gmail & Sessions

- [ ] OAuth persistence
- [ ] Token renewal
- [ ] Sessions after restart
- [ ] Incremental sync
- [ ] Historical import
- [ ] Duplicate detection
- [ ] Real connection states
- [ ] Error handling

---

## Phase 3: User Experience

- [ ] Greeting with name instead of email
- [ ] Remove demo labels from personal space
- [ ] Fix route/section mismatches
- [ ] Fix sidebar overflow
- [ ] Resolve contradictory financial info
- [ ] Add charts
- [ ] Add categories
- [ ] Add actions to empty budgets
- [ ] Remove unnecessary technical terminology
- [ ] Separate academic/security lab from personal finance space

---

## Phase 4: App Organization (Navigation)

- [ ] Inicio
- [ ] Movimientos
- [ ] Análisis
- [ ] Presupuestos
- [ ] Ahorros y metas
- [ ] Suscripciones y pagos recurrentes
- [ ] Mis cuentas
- [ ] Asistente financiero
- [ ] Configuración
- [ ] Ayuda

---

## Phase 5: Financial Dashboard

- [ ] Bank balance (with sufficient evidence)
- [ ] Income
- [ ] Expenses
- [ ] Net flow
- [ ] Budgets
- [ ] Savings goals
- [ ] Expenses by category
- [ ] Monthly evolution
- [ ] Recent movements
- [ ] Upcoming known payments
- [ ] Personalized recommendations
- [ ] Alerts on pending data
- [ ] Period/account selection
- [ ] Real data charts with empty states

---

## Phase 6: Classification & Movements

- [ ] Hybrid classification (symbolic + neural)
- [ ] Search & filter movements
- [ ] Edit categories
- [ ] Review possible duplicates
- [ ] Identify internal transfers
- [ ] Group review similar movements
- [ ] Explicit confirmation of corrections
- [ ] Local learning from user corrections

---

## Phase 7: Financial Assistant

- [ ] Safe Markdown
- [ ] Bold, headings, lists, tables
- [ ] Financial cards
- [ ] Charts when needed
- [ ] Conversation history
- [ ] New conversation
- [ ] Copy responses
- [ ] Regenerate responses
- [ ] Cancel generation
- [ ] Processing indicators
- [ ] Auto-scroll
- [ ] Persistent conversational memory
- [ ] Hide Horn predicates, internal states, JSON, technical traces
- [ ] Keep scientific evidence in advanced/academic section
- [ ] Keep DeepSeek as neural provider
- [ ] Local financial calculations
- [ ] No private data to external providers without authorization

---

## Phase 8: New User Tutorial

- [ ] Interactive onboarding
- [ ] What is the app
- [ ] Purpose & functionality
- [ ] How it works
- [ ] User financial goals
- [ ] Connect accounts via available sources
- [ ] Review movements
- [ ] Create budgets
- [ ] Set goals
- [ ] Use assistant
- [ ] Skip/continue/repeat
- [ ] Save progress

---

## Phase 9: Visual Design (Provisional)

- [ ] Aivra Digital colors: #0EA5E9, #16A34A, #0B1220, #F2F4F7, #FFFFFF
- [ ] Responsive design
- [ ] Light/dark mode
- [ ] Smooth animations
- [ ] Accessibility
- [ ] Reusable components
- [ ] No final logo, no name change (FYN branding separate)

---

## Phase 10: Validation & Continuity

- [ ] Run existing tests
- [ ] Add tests for each fix
- [ ] Playwright for real flows
- [ ] Verify: Login, Gmail, Navigation, Persistence, Financial coherence, Movement review, Chatbot, Tutorial, Mobile/Desktop, Academic agent
- [ ] Small phases, independent commits
- [ ] Update progress log after each phase
- [ ] Priority: Financial integrity & academic delivery first, then UX
- [ ] No declaring tests passed without running them
- [ ] No stable release with accounting blocks

---

## Next Action

**Fix `_extract_movements()` in `statement_verifier.py`** to extract amounts from descriptions and use running balance for debit/credit determination.