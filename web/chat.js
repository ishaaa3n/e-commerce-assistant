const $ = s => document.querySelector(s)
const input = $('textarea')
const form = $('form')
const examples = [
  "I received my order yesterday, but I'm not happy with the product. I want my money back.",
  "My personalized mug arrived broken. Can I get a refund? ORD-1001",
  "ORD-1005. My headphones arrived broken, the phone case is missing, and I want to return the charger.",
  "What is your policy for personalized items that arrive damaged?"
]
// Old transcripts may contain offers that expired under the updated handbook.
let chat = sessionStorage.groqChatV3 || crypto.randomUUID()
sessionStorage.groqChatV3 = chat
let turns = JSON.parse(sessionStorage.groqTurnsV3 || '[]')
let busy = false
fetch('/api/assistant').then(response => response.json()).then(info => {
  $('#engine').textContent = info.provider + '  ·  ' + info.model + '  ·  v' + info.version
}).catch(() => { $('#engine').textContent = 'Assistant unavailable' })

function add(parent, tag, content, style) {
  const node = document.createElement(tag)
  node.textContent = content
  if (style) node.className = style
  parent.append(node)
  return node
}

function scrollDown() {
  $('#scroll').scrollTop = $('#scroll').scrollHeight
}

function draw() {
  const last = turns.at(-1)
  const steps = $('#steps')
  steps.replaceChildren()
  if (last?.reply?.tools?.length) {
    for (const name of last.reply.tools) add(steps, 'div', '✓  ' + name)
  } else if (last?.reply?.checked) {
    add(steps, 'div', '✓  ' + last.reply.checked)
  } else if (last?.reply?.ask === 'clarify') {
    steps.textContent = 'Clarifying your question. No tools needed.'
  } else {
    steps.textContent = last?.error || (busy ? 'Waiting for Groq…' : 'Tools used for your next message will appear here.')
  }
  $('#welcome').hidden = !!turns.length
  $('#messages').replaceChildren()
  for (const turn of turns) {
    add($('#messages'), 'div', turn.text, 'user')
    const answer = add($('#messages'), 'article', '')
    answer.dataset.ask = turn.reply?.ask || ''
    if (!turn.reply) {
      answer.textContent = turn.error || 'Checking your order and the handbook…'
      continue
    }
    if (turn.reply.answer) add(answer, 'p', turn.reply.answer)
    for (const item of turn.reply.results) {
      const name = item.item && item.item !== 'Item' ? item.item + ' · ' : ''
      if (item.status !== 'More information' || name) add(answer, 'strong', name + item.status)
      if (!turn.reply.answer) add(answer, 'p', item.message)
      if (item.request) {
        const receipt = add(answer, 'div', '', 'receipt')
        add(receipt, 'b', 'Demo · ' + item.request.action + ' processing')
        add(receipt, 'span', 'Reference ' + item.request.reference)
      }
      if (!item.refs.length) continue
      const info = add(answer, 'details', '')
      add(info, 'summary', 'Policy references · ' + item.refs.map(r => r.code).join(', '))
      for (const r of item.refs) {
        const link = add(info, 'a', r.code + '  ' + r.title + ' · p. ' + r.page + ' ↗')
        link.href = '/handbook.pdf#page=' + r.page
        link.target = '_blank'
        add(info, 'p', r.text)
      }
    }
    if (turn.reply.tools?.length) {
      const trace = add(answer, 'details', '')
      add(trace, 'summary', 'Groq · Tools used (' + turn.reply.tools.length + ')')
      add(trace, 'p', turn.reply.model)
      add(trace, 'p', turn.reply.tools.join(' → '))
    }
  }
  const field = turns.at(-1)?.reply?.ask
  for (const action of turns.at(-1)?.reply?.actions || []) {
    const label = 'Start ' + action
    add($('#messages'), 'button', label, 'choice').onclick = () => submit(label)
  }
  if (['used', 'damaged', 'identity'].includes(field)) {
    for (const choice of ['Yes', 'No']) {
      add($('#messages'), 'button', choice, 'choice').onclick = () => submit(choice)
    }
  }
  scrollDown()
}

async function submit(text) {
  if (busy || !text.trim()) return
  busy = true
  $('#send').disabled = $('#reset').disabled = true
  input.value = ''
  const turn = {text: text.trim()}
  turns.push(turn)
  draw()
  try {
    const response = await fetch('/api/message', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({chat, message: turn.text})
    })
    if (!response.ok) {
      const error = await response.json()
      if (typeof error.detail === 'string') turn.error = error.detail
      throw Error()
    }
    turn.reply = await response.json()
    sessionStorage.groqTurnsV3 = JSON.stringify(turns)
  } catch {
    turn.error ||= 'Unable to reach the assistant. Please retry.'
    input.value = turn.text
  } finally {
    busy = false
    $('#send').disabled = $('#reset').disabled = false
    draw()
    input.focus()
  }
}

form.onsubmit = e => { e.preventDefault(); submit(input.value) }
input.onkeydown = e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    submit(input.value)
  }
}
$('#reset').onclick = () => {
  sessionStorage.groqChatV3 = chat = crypto.randomUUID()
  sessionStorage.groqTurnsV3 = '[]'
  turns = []
  input.value = ''
  draw()
  input.focus()
}
document.querySelectorAll('#examples button').forEach((button, index) => {
  button.onclick = () => submit(examples[index])
})
const narrow = matchMedia('(max-width: 800px)')
if (narrow.matches) $('#orders').open = false
fetch('/api/orders').then(r => r.json()).then(orders => {
  for (const [id, [age, products]] of Object.entries(orders)) {
    const button = add($('#list'), 'button', '')
    const names = Object.entries(products).map(([name, custom]) => custom ? 'Personalized ' + name.toLowerCase() : name)
    add(button, 'span', id + '  ＋')
    add(button, 'strong', names.length === 1 ? names[0] : '3 items')
    add(button, 'small', names.length === 1 ? (age === 1 ? 'Delivered yesterday' : 'Delivered ' + age + ' days ago') : names.join(', '))
    button.onclick = () => {
      input.value = (input.value.replace(/ORD-\d+/g, '').trim() + ' ' + id).trim()
      if (narrow.matches) $('#orders').open = false
      input.focus()
    }
  }
}).catch(() => { $('#list').textContent = 'Sample orders unavailable.' })
draw()
