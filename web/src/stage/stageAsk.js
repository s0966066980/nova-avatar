// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

/** 點圖提問與延伸詢問：麥克風兩旁的四張圖，以及回答後的句子框。 */

import { textColumns } from './stageCaptionLine.js'

// Every picture the console offers, in the order it lists them. They are names in the
// Bootstrap Icons font or in stageIcons.css.
export const ASK_ICONS = `sailboat pool fork-knife car-front-fill cup-hot-fill egg-fried cup-straw cake2-fill
restroom key-fill door-open-fill luggage-fill wifi bell-fill telephone-fill credit-card-fill gift-fill bag-fill shop
basket-fill bus-front-fill taxi-front-fill train-front-fill bicycle scooter airplane-fill map-fill geo-alt-fill compass-fill
building-fill sunset-fill cloud-sun-fill umbrella-fill flower1 droplet-fill life-preserver heart-fill balloon-fill
camera-fill ticket-perforated-fill clock-fill person-raised-hand person-walking`.split(/\s+/)
export const ASK_COLORS = ['#3d8fe0', '#2a56b0', '#168a93', '#e58422', '#2f9e62', '#7a55b8']

const escapeText = value => String(value ?? '').replace(/[&<>"']/g, char => `&#${char.charCodeAt(0)};`)

export const askPictures = items => items.map((item, n) =>
  `<button type="button" class="ask-picture" data-ask="${n}" aria-label="${escapeText(item.question)}" style="--ask-color:${escapeText(item.color)}"><i class="bi bi-${escapeText(item.icon)}" aria-hidden="true"></i></button>`
).join('')

export const followUpBoxes = questions => questions.map((question, n) =>
  `<button type="button" class="follow-up" data-follow="${n}" style="--length:${Math.ceil(textColumns(question) / 2)}">${escapeText(question)}</button>`
).join('')

/** The four pictures in use; none when the setting cannot be read. */
export function activeAskItems(stage) {
  const items = stage?.ask_sets?.[stage.ask_set]?.items
  return Array.isArray(items) ? items : []
}
