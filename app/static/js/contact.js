const draft = document.querySelector('#draft');
const message = document.querySelector('#message');
const topic = document.querySelector('#topic');
draft.hidden = false;
message.oninput = () => message.setCustomValidity('');
draft.onclick = () => {
  const body = message.value.trim();
  if (!body) {
    message.setCustomValidity('Enter a message before opening your email app.');
    message.reportValidity();
    return;
  }
  const address = document.querySelector('#address').href;
  const subject = encodeURIComponent('HiveFlow · ' + topic.value);
  window.location.href = address + '?subject=' + subject + '&body=' + encodeURIComponent(body);
};
