const key = 'haiyong.savedText.v1'
function list() {
  const saved = wx.getStorageSync(key)
  return Array.isArray(saved) ? saved : []
}
function keep(id, label, fields) {
  const rows = list()
  const previous = rows.find(row => row.id === id)
  wx.setStorageSync(key, [{ ...previous, id, label, ...fields }, ...rows.filter(row => row.id !== id)])
}
module.exports = { list, keep }

