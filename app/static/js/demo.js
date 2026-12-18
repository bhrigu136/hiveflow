(() => {
  const get = selector => document.querySelector('#demo ' + selector);
  const stages = ['Pending', 'In progress', 'Completed'];
  const form = get('form');
  const input = get('#title');
  const lanes = get('#lanes');
  let tasks;

  function element(tag, value, parent) {
    const node = document.createElement(tag);
    node.textContent = value;
    parent.append(node);
    return node;
  }

  function showNotes(open) {
    lanes.hidden = open;
    get('article').hidden = !open;
    get('#board').setAttribute('aria-pressed', String(!open));
    get('#notes').setAttribute('aria-pressed', String(open));
    form.hidden = true;
  }

  function render(message) {
    showNotes(false);
    lanes.replaceChildren();
    stages.forEach((stage, index) => {
      const group = tasks.filter(task => task.stage === index);
      const lane = element('section', '', lanes);
      const heading = element('h3', stage, lane);
      element('small', group.length, heading);
      if (!group.length) element('p', 'No tasks here yet', lane);
      group.forEach(task => {
        const card = element('div', '', lane);
        const label = element('small', task.priority, card);
        label.className = task.priority;
        element('h4', task.title, card);
        const row = element('div', '', card);
        const person = element('span', task.owner, row);
        person.dataset.initial = task.owner[0];
        const next = (index + 1) % stages.length;
        const move = element('button', ['Start →', 'Finish ✓', '↺ Reopen'][index], row);
        move.setAttribute('aria-label', move.textContent + ' ' + task.title);
        move.onclick = () => {
          task.stage = next;
          render(task.title + ' moved to ' + stages[next] + '.');
          lanes.children[next].querySelectorAll('button')[tasks.filter(
            t => t.stage === next).indexOf(task)].focus();
        };
      });
    });
    get('output').textContent = tasks.filter(t => t.stage === 2).length + ' of ' + tasks.length + ' completed';
    get('[role=status]').textContent = message;
  }

  function reset() {
    tasks = [
      ['Design the brand kit', 'Maya', 'High', 0],
      ['Write homepage copy', 'Leo', 'Medium', 0],
      ['Build portfolio page', 'Aria', 'Medium', 1],
      ['Edit team portraits', 'Maya', 'Low', 1],
      ['Choose studio name', 'Leo', 'Low', 2],
      ['Register domain', 'Aria', 'High', 2]
    ].map(([title, owner, priority, stage]) => ({title, owner, priority, stage}));
    form.reset();
    input.setCustomValidity('');
    get('#convert').disabled = false;
    get('#convert').textContent = 'Create 2 tasks from notes';
    render('Move a task or open Meeting notes to add action items.');
  }

  get('#reset').onclick = reset;
  get('#board').onclick = () => showNotes(false);
  get('#notes').onclick = () => showNotes(true);
  get('#convert').onclick = event => {
    tasks.unshift(
      {title: 'Check mobile layout', owner: 'Maya', priority: 'High', stage: 0},
      {title: 'Draft launch announcement', owner: 'Leo', priority: 'Medium', stage: 0}
    );
    event.currentTarget.disabled = true;
    event.currentTarget.textContent = 'Tasks already created';
    render('Two tasks added to Pending for Maya and Leo.');
    get('#board').focus();
  };
  get('#add').onclick = () => {
    showNotes(false);
    form.hidden = false;
    input.focus();
  };
  get('#cancel').onclick = () => {
    form.hidden = true;
    get('#add').focus();
  };
  input.oninput = () => input.setCustomValidity(input.value.trim() ? '' : 'Enter a task name.');
  form.onsubmit = event => {
    event.preventDefault();
    if (!input.value.trim()) return;
    tasks.unshift({title: input.value.trim(), stage: 0, owner: 'You', priority: 'Medium'});
    form.reset();
    render('Your sample task was added to Pending.');
    get('#add').focus();
  };
  reset();
})();
