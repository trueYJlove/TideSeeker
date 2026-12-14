// JSDOM has no top layer. Provide only the missing open/close primitives;
// focus, cancellation and the target of each command are tested on the component.
HTMLDialogElement.prototype.showModal ??= function () { this.open = true; };
HTMLDialogElement.prototype.close ??= function () { this.open = false; };
