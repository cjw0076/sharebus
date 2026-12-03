/* Sharebus's literal Column, Text and reply Button subset of the A2UI Basic Catalog. */
(() => {
  'use strict';
  const version = 'v0.9.1';
  const catalog = 'https://a2ui.org/specification/v0_9_1/catalogs/basic/catalog.json';
  const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

  function surfaceNode(surface, update, onReply) {
    if (surface?.catalogId !== catalog || typeof surface.surfaceId !== 'string' ||
        !surface.surfaceId.startsWith('output-') || !uuid.test(surface.surfaceId.slice(7)) ||
        update?.surfaceId !== surface.surfaceId || !Array.isArray(update.components)) return null;
    const components = update.components;
    if (![3, 5].includes(components.length) || components.some(c => !c || typeof c.id !== 'string')) return null;
    const byId = new Map(components.map(c => [c.id, c]));
    const root = byId.get('root');
    const supportsReply = components.length === 5;
    const children = supportsReply ? ['author', 'body', 'reply'] : ['author', 'body'];
    if (byId.size !== components.length || root?.component !== 'Column' ||
        !Array.isArray(root.children) || root.children.length !== children.length ||
        !children.every((id, i) => root.children[i] === id)) return null;

    const article = document.createElement('article');
    article.className = 'human-surface';
    for (const id of ['author', 'body']) {
      const component = byId.get(id);
      if (component?.component !== 'Text' || typeof component.text !== 'string') return null;
      const element = document.createElement('p');
      element.className = 'human-output-' + id;
      element.textContent = component.text;
      article.append(element);
    }
    if (supportsReply) {
      const button = byId.get('reply');
      const label = byId.get('reply-label');
      const event = button?.action?.event;
      const context = event?.context;
      if (button?.component !== 'Button' || button.child !== 'reply-label' ||
          label?.component !== 'Text' || typeof label.text !== 'string' ||
          event?.name !== 'replyToQuestion' || !uuid.test(context?.agentId) ||
          context.eventId !== surface.surfaceId.slice(7)) return null;
      const action = document.createElement('button');
      action.type = 'button';
      action.className = 'human-output-action';
      action.dataset.replyId = context.eventId;
      action.textContent = label.text;
      action.disabled = typeof onReply !== 'function';
      action.addEventListener('click', () => onReply?.({eventId: context.eventId, agentId: context.agentId}));
      article.append(action);
    }
    return article;
  }

  function render(container, messages, {onReply} = {}) {
    const fragment = document.createDocumentFragment();
    const seen = new Set();
    if (Array.isArray(messages)) {
      for (let i = 0; i + 1 < messages.length; i += 2) {
        const create = messages[i], update = messages[i + 1];
        if (create?.version !== version || update?.version !== version) continue;
        const id = create.createSurface?.surfaceId;
        if (seen.has(id)) continue;
        const article = surfaceNode(create.createSurface, update.updateComponents, onReply);
        if (article) {
          fragment.append(article);
          seen.add(id);
        }
      }
    }
    const active = container.contains(document.activeElement) && document.activeElement?.dataset.replyId;
    container.replaceChildren(fragment);
    if (active && uuid.test(active)) container.querySelector('[data-reply-id="' + active + '"]')?.focus({preventScroll:true});
    return seen.size;
  }
  window.SharebusHumanView = Object.freeze({render});
})();
