// Keep QApplication and the event loop on the calling thread. Python owns navigation.
#include "qt_render.h"
#include <QAccessible>
#include <QApplication>
#include <QGridLayout>
#include <QInputMethodEvent>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMouseEvent>
#include <QPainter>
#include <QPainterPath>
#include <QKeyEvent>
#include <QLabel>
#include <QLayout>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QRegularExpressionValidator>
#include <QPushButton>
#include <QScrollArea>
#include <QShortcut>
#include <QStyleOptionButton>
#include <QSyntaxHighlighter>
#include <QTest>
#include <QTextLayout>
#include <QTimer>
#include <memory>

namespace {
int argc = 1;
char name[] = "ozagia";
char *argv[] = {name, nullptr};
std::unique_ptr<QApplication> app;

class Diff : public QSyntaxHighlighter {
public:
    using QSyntaxHighlighter::QSyntaxHighlighter;
    void highlightBlock(const QString &line) override {
        if (line.startsWith('+')) setFormat(0, line.size(), QColor("#08643d"));
        if (line.startsWith('-')) setFormat(0, line.size(), QColor("#a32630"));
        if (line.startsWith("@@")) setFormat(0, line.size(), QColor("#334eaa"));
    }
};

// Wrap unbroken identifiers as well as prose. QLabel's default minimum width
// follows the longest word, which otherwise prevents narrow board reflow.
class Wrap : public QObject {
    QString original;
    QPushButton *button = nullptr;
    QString wrapped;
public:
    explicit Wrap(QLabel *label) : QObject(label), original(label->text()) {
        label->setAccessibleName(original);
        label->setFocusPolicy(Qt::NoFocus);
        label->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Fixed);
        label->installEventFilter(this);
    }
    explicit Wrap(QPushButton *row)
        : QObject(row), original(row->text().replace("&&", "&")), button(row) {
        button->setAccessibleName(original);
        button->setText({});
        button->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
        button->installEventFilter(this);
    }
private:
    void fit(QWidget *widget) {
        const int width = qMax(1, widget->contentsRect().width() - (button ? 32 : 0));
        QStringList lines;
        for (const auto &paragraph : original.split('\n')) {
            if (paragraph.isEmpty()) lines << "";
            QTextLayout layout(paragraph, widget->font());
            QTextOption options;
            options.setWrapMode(QTextOption::WrapAtWordBoundaryOrAnywhere);
            layout.setTextOption(options);
            layout.beginLayout();
            while (true) {
                auto line = layout.createLine();
                if (!line.isValid()) break;
                line.setLineWidth(width);
                lines << paragraph.mid(line.textStart(), line.textLength());
            }
            layout.endLayout();
        }
        wrapped = lines.join('\n');
        int total;
        if (button) {
            const bool dense = button->parentWidget()->objectName().startsWith("column-");
            total = lines.size() * button->fontMetrics().height() + (dense ? 16 : 24);
        } else {
            static_cast<QLabel *>(widget)->setText(wrapped);
            total = widget->sizeHint().height();
        }
        if (widget->minimumHeight() != total) widget->setFixedHeight(total);
    }
    bool eventFilter(QObject *obj, QEvent *e) override {
        if (e->type() == QEvent::Resize || e->type() == QEvent::Show)
            fit(static_cast<QWidget *>(obj));
        // A child QLabel would announce the button name twice in QAccessible.
        if (button && e->type() == QEvent::Paint) {
            QStyleOptionButton option;
            option.initFrom(button);
            if (button->isDown()) option.state |= QStyle::State_Sunken;
            QPainter painter(button);
            button->style()->drawControl(QStyle::CE_PushButton, &option, &painter, button);
            painter.setPen(button->palette().buttonText().color());
            painter.drawText(button->rect().adjusted(16, 0, -16, 0), Qt::AlignVCenter | Qt::AlignLeft, wrapped);
            return true;
        }
        return false;
    }
};

class Board : public QObject {
    QGridLayout *grid;
    QList<QWidget *> columns;
    int count = 0;
public:
    explicit Board(QWidget *board) : QObject(board) {
        while (board->layout()->count()) {
            auto *item = board->layout()->takeAt(0);
            columns << item->widget();
            columns.last()->layout()->setAlignment(Qt::AlignTop);
            columns.last()->layout()->setSpacing(5);
            delete item;
        }
        delete board->layout();
        grid = new QGridLayout(board);
        grid->setContentsMargins(0, 0, 0, 0);
        grid->setSpacing(12);
        board->installEventFilter(this);
        arrange(board->width());
    }
    void arrange(int width) {
        const int n = qBound(1, width / 280, columns.size());
        if (n == count) return;
        for (int i = 0; i < count; ++i) grid->setColumnStretch(i, 0);
        for (int i = 0; i < n; ++i) grid->setColumnStretch(i, 1);
        for (int i = 0; i < columns.size(); ++i) {
            grid->removeWidget(columns[i]);
            grid->addWidget(columns[i], i / n, i % n);
        }
        count = n;
    }
    bool eventFilter(QObject *obj, QEvent *e) override {
        if (e->type() == QEvent::Resize) arrange(static_cast<QWidget *>(obj)->width());
        return false;
    }
};

// A second, graphical hit area for the existing SDK buttons. All keyboard
// handling, accessibility and activation remain on those buttons.
class Graph : public QWidget {
    struct Vertex {
        QPushButton *button;
        QRect rect;
        QJsonArray links;
    };
    QMap<int, Vertex> nodes;
    const QColor ink{"#245c94"};
public:
    Graph(QWidget *group, QScrollArea *area, const QList<QPushButton *> &buttons) : QWidget(group) {
        setAccessibleName("Directed graph. Numbered text rows below.");
        QMap<int, int> counts;
        int last = 0, tallest = 0;
        for (auto *label : group->findChildren<QLabel *>()) {
            const auto data = QJsonDocument::fromJson(label->text().toUtf8()).array();
            const int index = data.at(0).toInt(), level = data.at(1).toInt();
            const int slot = counts[level]++;
            nodes.insert(index, {buttons.at(index), QRect(level * 245 + 30, slot * 83 + 24, 184, 48),
                                 data.at(2).toArray()});
            last = qMax(last, level);
            tallest = qMax(tallest, counts[level]);
            label->hide();
        }
        for (auto &node : nodes)
            node.rect.translate(0, (tallest - counts[node.rect.x() / 245]) * 83 / 2);
        setMinimumSize((last + 1) * 245, tallest * 83 + 14);
        connect(qApp, &QApplication::focusChanged, this, [this, area](QWidget *, QWidget *now) {
            update();
            for (const auto &node : nodes) {
                if (node.button != now) continue;
                area->ensureVisible(node.rect.center().x(), node.rect.center().y(), 110, 40);
            }
        });
    }
    void paintEvent(QPaintEvent *) override {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing);
        p.setPen(QPen(ink, 2));
        for (const auto &from : nodes) {
            for (const auto &edge : from.links) {
                const auto to = nodes.value(edge.toInt()).rect;
                const int dir = to.left() > from.rect.left() ? 1 : -1;
                const QPoint start(dir == 1 ? from.rect.right() : from.rect.left(),
                                   from.rect.center().y() - 6);
                const QPoint end(dir == 1 ? to.left() - 2 : to.right() + 2, to.center().y() + 6);
                QPainterPath path(start);
                if (qAbs(to.left() - from.rect.left()) == 245) {
                    path.cubicTo(start + QPoint(dir * 36, 0), end - QPoint(dir * 36, 0), end);
                } else {
                    // Route self, same-rank and long edges through a clear gutter.
                    const int lane = from.rect == to ? from.rect.top() - 13 : 5;
                    path.lineTo(start + QPoint(dir * 18, 0));
                    path.lineTo(start.x() + dir * 18, lane);
                    path.lineTo(end.x() - dir * 18, lane);
                    path.lineTo(end - QPoint(dir * 18, 0));
                    path.lineTo(end);
                }
                p.drawPath(path);
                p.drawLine(end, end - QPoint(dir * 8, 5));
                p.drawLine(end, end - QPoint(dir * 8, -5));
            }
        }
        for (auto i = nodes.cbegin(); i != nodes.cend(); ++i) {
            const bool focused = i->button->hasFocus();
            p.setPen(QPen(QColor(focused ? "#006657" : "#7692ae"), focused ? 3 : 1));
            p.setBrush(QColor(focused ? "#d9f4ee" : "#ffffff"));
            p.drawRoundedRect(i->rect, 7, 7);
            p.setPen(QColor("#17283b"));
            const auto text = QString::number(i.key() + 1) + " · " + i->button->accessibleName().simplified();
            p.drawText(i->rect.adjusted(9, 0, -9, 0), Qt::AlignVCenter | Qt::AlignLeft,
                       fontMetrics().elidedText(text, Qt::ElideMiddle, i->rect.width() - 18));
        }
    }
    void mousePressEvent(QMouseEvent *event) override {
        if (event->button() == Qt::LeftButton) pressed = event->pos();
    }
    void mouseReleaseEvent(QMouseEvent *event) override {
        if (event->button() != Qt::LeftButton) return;
        for (const auto &node : nodes) {
            if (!node.rect.contains(event->pos()) || !node.rect.contains(pressed)) continue;
            node.button->setFocus(Qt::MouseFocusReason);
            node.button->click();
            return;
        }
    }
    QPoint pressed;
    void testClick() {
        // Require real painted connector pixels before clicking the second node.
        const auto image = grab().toImage();
        if (nodes.size() < 2) return;
        for (int y = 0; y < image.height(); ++y)
            for (int x = 0; x < image.width(); ++x)
                if (image.pixelColor(x, y) == ink) {
                    QTest::mouseClick(this, Qt::LeftButton, Qt::NoModifier, (++nodes.cbegin())->rect.center());
                    return;
                }
    }
};

Graph *styleFrame(QWidget *root, const char *search, const char *input) {
    Graph *graph = nullptr;
    if (auto *group = root->findChild<QWidget *>("graph")) {
        const auto rows = root->findChildren<QPushButton *>(QRegularExpression("^row-"));
        auto *area = new QScrollArea(group);
        graph = new Graph(group, area, rows);
        area->setWidget(graph);
        area->setWidgetResizable(true);
        area->setFixedHeight(qMin(300, graph->minimumHeight() + 22));
        area->setFocusPolicy(Qt::NoFocus);
        group->layout()->addWidget(area);
        for (auto *label : root->findChildren<QLabel *>(QRegularExpression("^relation-")))
            rows.at(label->objectName().mid(9).toInt())->setAccessibleDescription(label->text());
    }
    static_cast<QVBoxLayout *>(root->layout())->addStretch();
    for (auto *group : root->findChildren<QWidget *>()) {
        const auto id = group->objectName();
        if (id == "board") new Board(group);
        if (!id.contains("-body-")) continue;
        group->layout()->setContentsMargins(0, 0, 0, 0);
        group->layout()->setSizeConstraint(QLayout::SetMinimumSize);
        group->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
        const auto pieces = group->findChildren<QLabel *>();
        QString text;
        for (auto *piece : pieces) text += piece->text();
        if (id.startsWith("board-body-")) {
            auto *parent = group->parentWidget()->layout();
            const int index = parent->indexOf(group);
            if (index > 0) {
                auto *row = qobject_cast<QPushButton *>(parent->itemAt(index - 1)->widget());
                if (row) row->setAccessibleDescription(text.left(512));
            }
        }
        const bool source = id.startsWith("code-") || id.startsWith("diff-");
        if (source || text.size() > 1024) {
            for (auto *piece : pieces) piece->hide();
            auto *editor = new QPlainTextEdit(group);
            editor->setReadOnly(true);
            editor->setTabChangesFocus(true);
            editor->setAccessibleName(!source ? "Details" : id.startsWith("code-") ? "Code" : "Diff");
            if (source) {
                QFont font("monospace");
                font.setStyleHint(QFont::Monospace);
                editor->setFont(font);
                editor->setLineWrapMode(QPlainTextEdit::NoWrap);
            }
            editor->setPlainText(text);
            editor->setFixedHeight(qBound(96, editor->fontMetrics().lineSpacing() *
                                          qMin(18, editor->blockCount()) + 36, 420));
            if (id.startsWith("diff-")) new Diff(editor->document());
            group->layout()->addWidget(editor);
            auto *parent = group->parentWidget()->layout();
            const int index = parent->indexOf(group);
            if (index > 0) {
                auto *row = qobject_cast<QPushButton *>(parent->itemAt(index - 1)->widget());
                if (row) {
                    QWidget::setTabOrder(row, editor);
                    editor->setAccessibleDescription(row->text().replace("&&", "&"));
                    if (id.startsWith("diff-") && row->text() == "Browse pinned tree")
                        editor->setAccessibleName("Pinned tree ID");
                }
            }
        } else {
            pieces.first()->setText(text);
            for (auto *piece : pieces.mid(1)) piece->hide();
        }
    }
    for (auto *label : root->findChildren<QLabel *>()) {
        label->setTextFormat(Qt::PlainText);
        label->setTextInteractionFlags(Qt::TextSelectableByMouse);
        if (label->objectName().startsWith("caption-")) {
            label->setStyleSheet("font-weight: bold; background: #e0eaf4; color: #244664; padding: 8px;");
            label->parentWidget()->setAccessibleName(label->text());
        }
        if (!label->isHidden()) new Wrap(label);
    }
    for (auto *button : root->findChildren<QPushButton *>()) {
        button->setAutoDefault(false);
        if (button->objectName().startsWith("row-")) {
            new Wrap(button);
            if (button->parentWidget()->objectName().startsWith("column-"))
                button->setAccessibleDescription((button->parentWidget()->accessibleName() + " " +
                                                  button->accessibleDescription()).trimmed());
        }
        for (auto key : {Qt::Key_Return, Qt::Key_Enter}) {
            auto *enter = new QShortcut(QKeySequence(key), button);
            enter->setContext(Qt::WidgetShortcut);
            QObject::connect(enter, &QShortcut::activated, button, &QPushButton::click);
        }
    }
    for (auto *field : root->findChildren<QLineEdit *>()) {
        const bool find = field->objectName() == "search";
        const QString hint = find ? "Ctrl+F · Enter to search" : "Ctrl+I · Enter to submit";
        auto *caption = new QLabel(root);
        caption->setTextFormat(Qt::PlainText);
        caption->setText(field->accessibleName() + "  ·  " + hint);
        caption->setStyleSheet("color: #244664; font-weight: bold;");
        new Wrap(caption);
        auto *box = static_cast<QVBoxLayout *>(root->layout());
        box->insertWidget(box->indexOf(field), caption);
        caption->stackUnder(field); // Qt accessibility child order follows stacking order.
        field->setText(QString::fromUtf8(find ? search : input));
        field->setAccessibleDescription(hint);
        field->setValidator(new QRegularExpressionValidator(
            QRegularExpression("[^\\x00\\r\\n]{0,1024}"), field));
        auto *shortcut = new QShortcut(find ? QKeySequence(QKeySequence::Find) : QKeySequence("Ctrl+I"), root);
        QObject::connect(shortcut, &QShortcut::activated, field, [field] {
            field->setFocus();
            field->selectAll();
        });
    }
    auto *escape = new QShortcut(QKeySequence(Qt::Key_Escape), root);
    auto *back = root->findChild<QPushButton *>("back");
    QObject::connect(escape, &QShortcut::activated,
                     back ? back : root->findChild<QPushButton *>("close"), &QPushButton::click);
    return graph;
}

class Window : public QScrollArea {
public:
    QEventLoop *active = nullptr;
    void resizeEvent(QResizeEvent *event) override {
        QScrollArea::resizeEvent(event);
        QTimer::singleShot(0, this, [this] { if (widget()) widget()->update(); });
    }
    void closeEvent(QCloseEvent *event) override {
        QScrollArea::closeEvent(event);
        if (active) active->quit();
    }
};
Window *window;
QByteArray result;

// Traverse the mounted Qt interfaces, including native child ordering. Never
// request Value or the text interface: both can contain editable content.
void accessibleControls(QAccessibleInterface *node, QJsonArray &items) {
    if (!node || !node->isValid() || node->state().invisible) return;
    QString role;
    switch (node->role()) {
    case QAccessible::Button: role = "button"; break;
    case QAccessible::EditableText: role = "text"; break;
    case QAccessible::StaticText: role = "label"; break;
    default: break;
    }
    if (!role.isEmpty()) {
        const auto state = node->state();
        items.append(QJsonObject{{"role", role}, {"name", node->text(QAccessible::Name)},
                                 {"description", node->text(QAccessible::Description)},
                                 {"focused", bool(state.focused)}, {"focusable", bool(state.focusable)},
                                 {"read_only", bool(state.readOnly)}, {"enabled", !state.disabled}});
    }
    for (int i = 0; i < node->childCount(); ++i) accessibleControls(node->child(i), items);
}
}

extern "C" bool host_begin() {
    if (QCoreApplication::instance()) return false;
    app.reset(new QApplication(argc, argv));
    app->setQuitOnLastWindowClosed(false);
    window = new Window;
    window->setFocusPolicy(Qt::NoFocus);
    window->setWidgetResizable(true);
    window->resize(980, 680);
    window->setStyleSheet(
        "QScrollArea, QWidget { background: #f5f8fc; color: #17283b; font-size: 15px; }"
        "QLabel#heading { font-size: 24px; font-weight: bold; padding: 4px 0 10px; }"
        "QLabel#selected { font-size: 18px; font-weight: bold; color: #244664; }"
        "QLabel#status { color: #166458; font-weight: bold; }"
        "QLineEdit, QPlainTextEdit { background: white; border: 2px solid #8499ae; padding: 7px; border-radius: 5px; }"
        "QLineEdit:focus, QPlainTextEdit:focus { border-color: #006657; }"
        "QPushButton { background: white; text-align: left; padding: 10px 14px;"
        " border: 2px solid #ccd8e4; border-radius: 6px; }"
        "QPushButton:hover { background: #e2f2f1; }"
        "QPushButton:focus { border-color: #006657; background: #d9f4ee; }"
        "QPushButton#back, QPushButton#close { color: #38516b; text-align: center; }");
    return true;
}

extern "C" void host_end() {
    result.clear();
    delete window;
    app.reset();
}

// Empty test key waits for real input. Other keys are private automation only.
extern "C" const char *host_step_v5(const char *records, const char *focus, const char *key,
                                    const char *search, const char *input, int (*tick)(), int interval) {
    try {
        result.clear();
        QEventLoop loop;
        std::unique_ptr<QWidget> root(ozmaQtRender(records,
            [&](const QString &id, const QString &event, const QString &value) {
                if (!result.isEmpty()) return;
                if (event == "activate" && value.isEmpty()) result = id.toUtf8();
                else if (event == "submit" && (id == "search" || id == "input") && !value.contains(QChar::Null))
                    result = id.toUtf8() + '\n' + value.toUtf8();
                else return;
                loop.quit();
            }));
        window->setWindowTitle(root->windowTitle());
        root->setWindowFlags(Qt::Widget);
        root->layout()->setContentsMargins(12, 12, 12, 12);
        root->layout()->setSizeConstraint(QLayout::SetMinAndMaxSize);
        auto *graph = styleFrame(root.get(), search, input);
        // Once draft text changes, only a new submit may create a reviewed
        // binding. Back and Close remain available to discard it.
        if (auto *field = root->findChild<QLineEdit *>("input")) {
            const auto rows = root->findChildren<QPushButton *>(QRegularExpression("^row-"));
            QObject::connect(field, &QLineEdit::textChanged, field, [rows] {
                for (auto *button : rows) button->setEnabled(false);
            });
        }
        auto *target = root->findChild<QWidget *>(QString::fromUtf8(focus));
        if (!target) return nullptr;
        window->setWidget(root.release());
        const bool firstShow = !window->isVisible();
        window->show();
        if (firstShow) window->activateWindow();
        target->setFocus();
        QTimer::singleShot(0, target, [target] {
            window->widget()->layout()->activate();
            window->ensureWidgetVisible(target);
        });
        const QByteArray action(key);
        QTimer refresh;
        if (tick) {
            QObject::connect(&refresh, &QTimer::timeout, &loop, [&] {
                if (result.isEmpty() && tick()) {
                    result = "@refresh";
                    if (auto *focused = window->focusWidget())
                        result += '\n' + focused->objectName().toUtf8();
                    loop.quit();
                }
            });
            refresh.start(interval == 250 ? 250 : 2000);
        }
        if (action == "wait-refresh") {
            QTimer::singleShot(6000, &loop, &QEventLoop::quit);
        } else if (!action.isEmpty()) {
            QTimer::singleShot(0, &loop, [&] {
                if (!QTest::qWaitForWindowActive(window, 1000)) {
                    loop.quit();
                    return;
                }
                if (action == "graph-click") {
                    if (graph) graph->testClick();
                } else if (action == "render-accessibility") {
                    QJsonArray items;
                    accessibleControls(QAccessible::queryAccessibleInterface(window), items);
                    result = QJsonDocument(items).toJson(QJsonDocument::Compact);
                } else if (action == "render-board") {
                    auto *first = window->findChild<QWidget *>("column-0");
                    auto *second = window->findChild<QWidget *>("column-1");
                    QTest::qWait(30);
                    if (first && second && first->x() < second->x()) {
                        window->resize(390, 600);
                        QTest::qWait(30);
                        if (first->x() == second->x() && first->y() < second->y() &&
                            window->widget()->width() <= window->viewport()->width())
                            result = window->focusWidget()->objectName().toUtf8();
                    }
                } else if (action == "render-source") {
                    QTest::keyClick(window->focusWidget(), Qt::Key_Tab);
                    auto *editor = qobject_cast<QPlainTextEdit *>(window->focusWidget());
                    if (editor && editor->isReadOnly() && editor->toPlainText().size() > 1024 &&
                        editor->lineWrapMode() == QPlainTextEdit::NoWrap &&
                        editor->fontMetrics().horizontalAdvance('i') == editor->fontMetrics().horizontalAdvance('W'))
                        result = editor->accessibleName().toUtf8();
                } else if (action == "render") {
                    QCoreApplication::sendPostedEvents(nullptr, QEvent::LayoutRequest);
                    window->widget()->layout()->activate();
                    const auto image = window->grab();
                    const auto path = qEnvironmentVariable("OZAGIA_NATIVE_TEST_PNG");
                    const bool save = qgetenv("OZAGIA_NATIVE_TEST") == "1" && !path.isEmpty();
                    if (!image.isNull() && (!save || image.save(path, "PNG")))
                        result = window->focusWidget()->objectName().toUtf8();
                } else if (action.startsWith("search:") || action.startsWith("submit:")) {
                    const bool find = action.startsWith("search:");
                    QTest::keyClick(window->focusWidget(), find ? Qt::Key_F : Qt::Key_I, Qt::ControlModifier);
                    if (window->focusWidget()->objectName() != (find ? "search" : "input")) {
                        loop.quit();
                        return;
                    }
                    QTest::keyClick(window->focusWidget(), Qt::Key_Backspace);
                    const auto query = QString::fromUtf8(action.mid(7));
                    if (!query.contains(QRegularExpression("[^ -~]"))) {
                        QTest::keyClicks(window->focusWidget(), query);
                    } else {
                        QInputMethodEvent commit;
                        commit.setCommitString(query);
                        QApplication::sendEvent(window->focusWidget(), &commit);
                    }
                    QTest::keyClick(window->focusWidget(), Qt::Key_Return);
                } else if (action == "enter" || action == "escape" || action == "backtab-enter") {
                    if (action == "backtab-enter") QTest::keyClick(window->focusWidget(), Qt::Key_Backtab);
                    QTest::keyClick(window->focusWidget(), action == "escape" ? Qt::Key_Escape : Qt::Key_Return);
                } else {
                    if (action == "tab-space") QTest::keyClick(window->focusWidget(), Qt::Key_Tab);
                    if (action == "backtab-space") QTest::keyClick(window->focusWidget(), Qt::Key_Backtab);
                    QTest::keyClick(window->focusWidget(), Qt::Key_Space);
                }
                loop.quit();
            });
        }
        window->active = &loop;
        loop.exec();
        window->active = nullptr;
        delete window->takeWidget();
        return result.constData();
    } catch (...) {
        return nullptr;
    }
}

extern "C" const char *host_step_v4(const char *records, const char *focus, const char *key,
                                    const char *search, const char *input, int (*tick)()) {
    return host_step_v5(records, focus, key, search, input, tick, 2000);
}

extern "C" const char *host_step_v3(const char *records, const char *focus, const char *key,
                                    const char *search, const char *input) {
    return host_step_v4(records, focus, key, search, input, nullptr);
}
