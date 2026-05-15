# SEGURANÇA SISTEMA — Proteção contra engenharia reversa e crack

## Pergunta do usuário

> Preciso criar uma forma de poder instalar um setup do Oraculo em algum
> PC de forma que nosso sistema e engine fique seguro contra engenharia
> reversa ou hack. Preciso que seja também vinculado ao PC que foi
> instalado sem possibilidade de crack — tipo vincular com hash do número
> do processador, placa mãe, HD, etc.
>
> Sei que tem um ditado que diz: "o que um homem faz o outro pode hackear".
> Me diga suas ideias.

---

## A realidade

Python é **fundamentalmente difícil** de proteger — o código é interpretado,
o bytecode é reversível. Nenhuma solução é "à prova de crack", mas você
pode criar **camadas de fricção** que filtram 95-99% dos atacantes
casuais. Cracker experiente vai conseguir, mas o custo (semanas de
trabalho, reverter Nuitka + license server + anti-debug) precisa ser
**maior** que o valor da licença para não compensar.

---

## As 3 camadas que faria sentido combinar

### 1. Compilação (não obfuscação básica)

Esquece PyInstaller — é desempacotado em 5 minutos com `pyinstxtractor`
+ `uncompyle6`. Opções reais:

- **Nuitka** — converte Python em C, gera binário nativo. Muito mais
  difícil de reverter. Free.
- **PyArmor Pro modo super** — encripta bytecode em runtime, com binding
  de hardware embutido. ~$500/ano. Já testado em produção.
- **Mover algoritmos críticos** (engine de cluster, fórmula de volume)
  para **DLL C++** chamada via `cffi`. Esses 200-300 linhas viram opaco.
  Resto do Python pode ser obfuscado.

### 2. Hardware binding

Coletar fingerprint do PC:

- CPU ID via `wmic cpu get processorid`
- Volume serial do disco C:
- MAC address da placa de rede
- Machine GUID do Windows
  (`HKLM\Software\Microsoft\Cryptography\MachineGuid`)
- Hash SHA256 dos 4 → ID único do PC

**Combina 3-4 (não 1 só)** — se usuário trocar 1 componente, ainda valida.
Se trocar tudo, precisa renovar licença.

### 3. License server + token assinado

- Servidor simples (Flask + SQLite + RSA): client envia hardware
  fingerprint, recebe token assinado com sua chave privada
- Token tem `{hardware_hash, expiry, user_id, signature}`
- Client verifica com chave pública embutida (compilada via Nuitka)
- Validação online a cada N dias + grace period offline
  (importante pra trading real — não pode travar em horário de mercado)

---

## Específico pro caso Oraculo

Riscos do contexto trading:

- Sistema **NÃO pode** travar em horário de mercado (perda de dinheiro real)
- Usuário pode formatar PC e perder licença → precisa portal pra reativar
- MT5 só roda em Windows — então focar Windows-only simplifica

---

## Recomendação prática (3 tiers)

### Tier 1 — Rápido (~1 semana)

```
- PyArmor Pro com binding de hardware
- Validação offline + check online semanal
- Fingerprint = hash(CPU + MachineGUID + MAC)
```

**Custo:** ~$500/ano.
**Filtra:** 90% dos atacantes.

### Tier 2 — Sólido (~1 mês)

```
- Nuitka build standalone (.exe único)
- Engine + StrategyBuilder em DLL C++ (cffi)
- License server próprio (Flask + RSA + sqlite)
- Activation portal web (gera token pra hardware específico)
```

**Custo:** hosting servidor (~$5/mês).
**Filtra:** 98% dos atacantes.

### Tier 3 — Paranoia (~3 meses)

```
- Tudo do Tier 2 +
- Anti-debug (detectar IsDebuggerPresent, x64dbg)
- Anti-VM (recusa rodar em VirtualBox/VMware)
- Code virtualization (VMProtect ou Themida — caro mas brutal)
- Self-modifying critical paths
```

**Custo:** VMProtect ~$500/seat.
**Filtra:** ~99.5%.

---

## O ditado é verdade — mas com nuance

> "O que um homem faz outro pode hackear" — sim, **eventualmente**. Mas:

- Se cracker leva 2 meses pra crackear uma versão, e você lança versão
  nova a cada 3 meses → ele **nunca alcança**
- Server-side validation de operações críticas (ex: log de trades passa
  pelo seu servidor) → mesmo quem cracka o cliente, sem servidor não opera

---

## Onde NÃO vale gastar tempo

- Obfuscação só de strings/nomes de variáveis (5 min pra reverter)
- Checagens de licença em 1 só lugar do código (basta NOP a função)
- Validação puramente local sem servidor (cracker substitui resposta)

## Onde VALE gastar

- Mover lógica única pro servidor (mesmo que seja um pedaço)
- Compilar algo realmente nativo (Nuitka/C++)
- Hardware binding com 3+ componentes

---

## Próximos passos sugeridos

1. **Decidir o tier** (1, 2 ou 3) baseado em orçamento e valor da licença
2. **Prototipar hardware fingerprint** em Python puro pra validar a ideia
3. **Setup do license server** (Flask + SQLite + RSA) em VPS barato
4. **Activation portal web** para emissão/revogação de tokens
5. **Build pipeline** (Nuitka ou PyArmor) integrado ao processo de release
6. **Política de renovação** (formatação, troca de PC, etc.)

---

*Documento criado em 2026-05-09 a partir de conversa sobre proteção do
sistema Oraculo contra engenharia reversa e cracking.*
