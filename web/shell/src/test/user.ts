import { act, fireEvent, screen, within } from "@testing-library/react";

type Name = string | RegExp;

/** The page's own column, without the left one and what is open beside it. */
export const page = () => within(screen.getByRole("main"));
export const left = () => within(screen.getByRole("navigation", { name: "左栏" }));
export const beside = () => within(document.querySelector<HTMLElement>("aside")!);
export const dialog = async () => within(await screen.findByRole("dialog"));

export async function click(at: HTMLElement | Promise<HTMLElement>) {
  const target = await at;
  await act(async () => {
    fireEvent.click(target);
    await Promise.resolve();
  });
}

export function type(at: HTMLElement, value: string) {
  fireEvent.change(at, { target: { value } });
}

/** Types over a text that saves itself, and leaves it. */
export function retype(at: HTMLElement, value: string) {
  type(at, value);
  fireEvent.blur(at);
}

export async function send(at: HTMLElement, text: string) {
  type(at, text);
  await act(async () => {
    fireEvent.keyDown(at, { key: "Enter" });
    await Promise.resolve();
  });
}

/** Opens a menu and takes the entry of that name. */
export async function choose(opener: HTMLElement | Promise<HTMLElement>, entry: Name) {
  await click(opener);
  await click(within(await screen.findByRole("menu")).getByRole("menuitem", { name: entry }));
}

/** Goes to another page by its address, up to where its column stands. */
export async function visit(hash: string) {
  await act(async () => {
    window.location.hash = hash;
    await new Promise((done) => setTimeout(done));
  });
}
